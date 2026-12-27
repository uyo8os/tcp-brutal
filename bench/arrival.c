// SPDX-License-Identifier: GPL-2.0
// Guest-only IPv4 instrumentation. The isolated Netem link ignores DSCP.
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <linux/proc_fs.h>
#include <linux/seq_file.h>
#include <linux/tracepoint.h>
#include <net/ip.h>
#include <trace/events/tcp.h>
#include "brutal.h"

#define N 16
#ifndef LOSS_STREAK
#define LOSS_STREAK 2
#endif
#ifdef HOLDOUT
// Seeded separately from the Netem RNG. Decide only after the specified
// attempts have been discarded and a backup has already been selected.
static unsigned int split;
module_param(split, uint, 0444);
static bool withhold(void)
{
    split ^= split << 13;
    split ^= split >> 17;
    split ^= split << 5;
    return split & 1;
}
#endif
static bool replay, inject;
module_param(replay, bool, 0444);
module_param(inject, bool, 0444);

struct event
{
    char type;
    u8 flow;
    u32 seq, end, point;
    u64 at, bytes;
};
static struct event logbuf[16384];
static unsigned int used, overflow;
static DEFINE_SPINLOCK(loglock);
static struct tracepoint *probe;
static struct proc_dir_entry *file;
struct connection
{
    u32 head, attempts, eligible, rx, selected;
    bool seen;
    u64 first, last;
};
static struct connection c[N];

static void record(char type, int idx, u32 seq, u32 end, u32 point, u64 bytes, u64 at)
{
    spin_lock_bh(&loglock);
    if (used < ARRAY_SIZE(logbuf))
        logbuf[used++] = (struct event){type, idx + 1, seq, end, point, at, bytes};
    else
        overflow++;
    spin_unlock_bh(&loglock);
}

// tcp_probe runs at entry to tcp_rcv_established. rcv_nxt is the gap
// before this segment. bytes_received is in the same stream as recv().
static void incoming(void *ctx, struct sock *sk, const struct sk_buff *skb)
{
    unsigned int i = ntohs(inet_sk(sk)->inet_dport) - 9021;
    const struct tcp_sock *tp;
    const struct iphdr *ip;
    u64 at;
    if (i >= N || sk->sk_family != AF_INET || inet_sk(sk)->inet_saddr != htonl(0x0a5a0001))
        return;
    at = ktime_get_ns() / 1000;
    if (!c[i].rx++)
        c[i].first = at;
    c[i].last = at;
    tp = tcp_sk(sk);
    ip = ip_hdr(skb);
    if ((ip->tos & 0xfc) == 0x20 || (ip->tos & 0xfc) == 0x40)
        record((ip->tos & 0xfc) == 0x20 ? 'C' : 'R', i, TCP_SKB_CB(skb)->seq,
               TCP_SKB_CB(skb)->end_seq, tp->rcv_nxt, tp->bytes_received, at);
}

// RFC 2883. A duplicate is below the ACK or contained in the second block.
static void dsack(int i, const struct tcphdr *th)
{
    int left = th->doff * 4 - sizeof(*th);
    const u8 *p = (const u8 *)(th + 1);
    while (left > 0)
    {
        unsigned int n;
        if (*p == TCPOPT_EOL)
            break;
        if (*p == TCPOPT_NOP)
        {
            p++;
            left--;
            continue;
        }
        if (left < 2 || p[1] < 2 || p[1] > left)
            return;
        n = p[1];
        if (*p == TCPOPT_SACK && n >= 10 && (n - 2) % 8 == 0)
        {
            u32 a = get_unaligned_be32(p + 2), b = get_unaligned_be32(p + 6), ack = ntohl(th->ack_seq);
            bool below = before(a, ack) && !after(b, ack);
            bool inside = n >= 18 && !before(a, get_unaligned_be32(p + 10)) &&
                          !after(b, get_unaligned_be32(p + 14));
            if (before(a, b) && (below || inside))
                record('D', i, a, b, ack, inside, ktime_get_ns() / 1000);
            return;
        }
        left -= n;
        p += n;
    }
}

static unsigned int output(void *priv, struct sk_buff *skb, const struct nf_hook_state *state)
{
    struct sock *sk = state->sk;
    struct tcp_sock *tp;
    const struct tcphdr *th;
    unsigned int i, len, off;
    struct connection *f;
    u32 seq;
    bool copy;
    if (!sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
        sk->sk_family != AF_INET || sk->sk_state != TCP_ESTABLISHED)
        return NF_ACCEPT;
    off = skb_transport_offset(skb);
    th = tcp_hdr(skb);
    if (off + sizeof(*th) > skb_headlen(skb) || th->doff < 5 || off + th->doff * 4 > skb_headlen(skb) ||
        th->syn || th->fin || th->rst || !th->ack)
        return NF_ACCEPT;
    if (inet_sk(sk)->inet_saddr == htonl(0x0a5a0001))
    {
        i = ntohs(th->dest) - 9021;
        if (i < N)
            dsack(i, th);
        return NF_ACCEPT;
    }
    i = sk->sk_num - 9021;
    if (i >= N || inet_sk(sk)->inet_saddr != htonl(0x0a590001))
        return NF_ACCEPT;
    len = skb->len - off - th->doff * 4;
    if (!len)
        return NF_ACCEPT;
    seq = ntohl(th->seq);
    tp = tcp_sk(sk);
    f = &c[i];
    copy = replay && !strcmp(inet_csk(sk)->icsk_ca_ops->name, "brutal") &&
           ((struct brutal *)inet_csk_ca(sk))->replaying;
    if (!copy)
    {
        if (seq != tp->snd_una || !before(seq, tp->snd_nxt))
            return NF_ACCEPT;
        if (!f->seen || f->head != seq)
        {
            f->seen = true;
            f->head = seq;
            f->attempts = 0;
            f->selected = inject && tp->sacked_out >= 32 && !skb_is_gso(skb) && (++f->eligible % 5) == 0;
        }
        f->attempts++;
        if (f->selected && f->attempts <= LOSS_STREAK)
        {
            record('X', i, seq, seq + len, f->attempts, tp->bytes_acked, ktime_get_ns() / 1000);
            consume_skb(skb);
            return NF_STOLEN;
        }
        if (f->attempts < 2)
            return NF_ACCEPT;
    }
#ifdef HOLDOUT
    if (copy && f->selected && f->attempts == LOSS_STREAK && f->head == seq && withhold())
    {
        record('W', i, seq, seq + len, f->attempts, tp->bytes_acked, ktime_get_ns() / 1000);
        consume_skb(skb);
        return NF_STOLEN;
    }
#endif
    if (skb_ensure_writable(skb, off))
    {
        record('E', i, seq, seq + len, 0, 0, ktime_get_ns() / 1000);
        return NF_ACCEPT;
    }
    ip_hdr(skb)->tos = (ip_hdr(skb)->tos & 3) | (copy ? 0x20 : 0x40);
    ip_send_check(ip_hdr(skb));
    record(copy ? 'T' : 'N', i, seq, seq + len, f->attempts, tp->bytes_acked, ktime_get_ns() / 1000);
    return NF_ACCEPT;
}
static int show_events(struct seq_file *s, void *v)
{
    unsigned int i, count, missed;
    spin_lock_bh(&loglock);
    count = used;
    missed = overflow;
    spin_unlock_bh(&loglock);
    seq_printf(s, "LOG %u %u\n", count, missed);
    for (i = 0; i < N; i++)
        if (READ_ONCE(c[i].rx))
            seq_printf(s, "PACKETS %u %u %llu %llu\n", i + 1, READ_ONCE(c[i].rx),
                       READ_ONCE(c[i].first), READ_ONCE(c[i].last));
    for (i = 0; i < count; i++)
    {
        const struct event *e = &logbuf[i];
        seq_printf(s, "EV %c %u %llu %u %u %u %llu\n", e->type, e->flow, e->at, e->seq, e->end, e->point, e->bytes);
    }
    return 0;
}
static const struct nf_hook_ops hook = {
    .hook = output,
    .pf = NFPROTO_IPV4,
    .hooknum = NF_INET_LOCAL_OUT,
    .priority = NF_IP_PRI_FIRST + 2,
};
static int attach_net(struct net *net)
{
    return nf_register_net_hook(net, &hook);
}
static void detach_net(struct net *net)
{
    nf_unregister_net_hook(net, &hook);
}
static struct pernet_operations nets = {.init = attach_net, .exit = detach_net};
static void locate(struct tracepoint *t, void *data)
{
    if (!strcmp(t->name, "tcp_probe"))
        probe = t;
}
static int __init start(void)
{
    int err;
    check_trace_callback_type_tcp_probe(incoming);
    for_each_kernel_tracepoint(locate, NULL);
    if (!probe)
        return -ENOENT;
    file = proc_create_single("arrival", 0400, NULL, show_events);
    if (!file)
        return -ENOMEM;
    err = tracepoint_probe_register(probe, incoming, NULL);
    if (!err)
    {
        err = register_pernet_subsys(&nets);
        if (err)
        {
            tracepoint_probe_unregister(probe, incoming, NULL);
            tracepoint_synchronize_unregister();
        }
    }
    if (err)
        proc_remove(file);
    return err;
}
static void __exit stop(void)
{
    unregister_pernet_subsys(&nets);
    synchronize_net();
    tracepoint_probe_unregister(probe, incoming, NULL);
    tracepoint_synchronize_unregister();
    proc_remove(file);
}
module_init(start);
module_exit(stop);
MODULE_LICENSE("GPL");
