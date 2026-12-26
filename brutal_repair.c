// SPDX-License-Identifier: GPL-2.0
// Optional IPv4 repair of retransmissions. Never retain a pointer into
// TCP's retransmit queue. The copy owns all packet data and a route ref.
#include <linux/delay.h>
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <linux/workqueue.h>
#include <net/ip.h>
#include "brutal.h"

static bool redundancy;
module_param(redundancy, bool, 0444);
MODULE_PARM_DESC(redundancy, "Protect selected IPv4 retransmits (experimental, default off)");

#if IS_ENABLED(CONFIG_NETFILTER)
static struct workqueue_struct *repair_wq;
static atomic_t pending = ATOMIC_INIT(0);
static atomic_t copies = ATOMIC_INIT(0);
static atomic_t candidates = ATOMIC_INIT(0);

static int copies_get(char *buf, const struct kernel_param *kp)
{
    return scnprintf(buf, PAGE_SIZE, "%d\n", atomic_read((atomic_t *)kp->arg));
}

static const struct kernel_param_ops stats_ops = {.get = copies_get};
module_param_cb(copies, &stats_ops, &copies, 0444);
module_param_cb(candidates, &stats_ops, &candidates, 0444);

struct repair
{
    struct work_struct work;
    struct sock *sk;
    struct sk_buff *copy;
    u32 seq;
    u32 dsack;
    u32 wait_us;
    u64 sent_us;
    unsigned long deadline;
};

static bool congested(const struct tcp_sock *tp)
{
    u32 base = tcp_min_rtt(tp);

    return base == ~0U || (tp->srtt_us >> 3) > base + max_t(u32, 4000, base / 10);
}

// Rescue a stalled feedback clock only. Once RACK has observed a later
// transmission, the native loss timer already has evidence to work with.
// Never retain an skb from the retransmit tree across the unlock.
static bool still_missing(struct sock *sk, const struct repair *r)
{
    const struct tcp_sock *tp = tcp_sk(sk);
    const struct sk_buff *head = tcp_rtx_queue_head(sk);
    const struct brutal *ca = inet_csk_ca(sk);

    if (!head || !ca->repaired || ca->last_una != r->seq ||
        TCP_SKB_CB(head)->seq != r->seq || !(TCP_SKB_CB(head)->sacked & TCPCB_SACKED_RETRANS) ||
        (TCP_SKB_CB(head)->sacked & TCPCB_SACKED_ACKED))
        return false;
    // Fail closed on any DSACK, existing reordering adaptation, or a
    // newer kernel retransmission. Never suppress genuine DSACK feedback.
    return tp->dsack_dups == r->dsack && !tp->rack.dsack_seen && tp->rack.reo_wnd_steps <= 1 &&
           tcp_skb_timestamp_us(head) <= r->sent_us &&
           tp->rack.mstamp < r->sent_us && tp->retrans_out &&
           !inet_csk(sk)->icsk_retransmits &&
           (tp->snd_nxt - tp->snd_una) >= tp->snd_wnd - tp->snd_wnd / 8 &&
           tp->rcv_nxt == ntohl(tcp_hdr(r->copy)->ack_seq);
}

static void send_repair(struct work_struct *work)
{
    struct repair *r = container_of(work, struct repair, work);
    struct sock *sk = r->sk;
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *ca = inet_csk_ca(sk);

    // Wait outside the socket lock and TCP path. The bounded workqueue
    // is drained on unload, including sleeping workers.
    usleep_range(r->wait_us, r->wait_us + 1000);
    lock_sock(sk);
    if (sk->sk_state == TCP_ESTABLISHED && inet_csk(sk)->icsk_ca_ops == &tcp_brutal_ops &&
        !time_after(jiffies, r->deadline) && !congested(tp) &&
        r->seq == tp->snd_una && tp->sacked_out && before(r->seq, tp->snd_nxt) &&
        still_missing(sk, r) && skb_dst(r->copy) && skb_dst(r->copy) == __sk_dst_get(sk) && READ_ONCE(skb_dst(r->copy)->obsolete) <= 0)
    {
        int status;

        // Account the skb to the original socket and traverse LOCAL_OUT again.
        // The socket lock serializes this guard with ordinary data sends.
        skb_set_owner_w(r->copy, sk);
        ca->replaying = 1;
        status = ip_local_out(sock_net(sk), sk, r->copy);
        if (net_xmit_eval(status) == 0)
        {
            ca->repair_sent = 1;
            ca->repair_dsack = (u16)r->dsack;
            atomic_inc(&copies);
        }
        ca->replaying = 0;
        r->copy = NULL;
    }
    release_sock(sk);
    kfree_skb(r->copy);
    sock_put(sk);
    kfree(r);
    atomic_dec(&pending);
}

static unsigned int protect_retransmit(void *priv, struct sk_buff *skb, const struct nf_hook_state *state)
{
    struct sock *sk = state->sk;
    const struct tcphdr *th;
    struct tcp_sock *tp;
    struct brutal *ca;
    struct repair *r;
    u32 seq, len;

    // This hook runs synchronously in the local TCP output path, before
    // conntrack and NAT. Ignore non-socket traffic, fragments and aggregates.
    if (!sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
        sk->sk_family != AF_INET || sk->sk_state != TCP_ESTABLISHED ||
        inet_csk(sk)->icsk_ca_ops != &tcp_brutal_ops || skb_is_gso(skb) ||
        ip_hdr(skb)->protocol != IPPROTO_TCP || ip_is_fragment(ip_hdr(skb)) ||
        !skb_dst(skb) || dst_xfrm(skb_dst(skb)) || skb_transport_offset(skb) + sizeof(*th) > skb_headlen(skb))
        return NF_ACCEPT;

    th = tcp_hdr(skb);
    if (!th->ack || th->syn || th->rst || th->fin || th->urg || th->doff < 5 ||
        skb_transport_offset(skb) + th->doff * 4 >= skb->len)
        return NF_ACCEPT;

    tp = tcp_sk(sk);
    seq = ntohl(th->seq);
    len = skb->len - skb_transport_offset(skb) - th->doff * 4;
    ca = inet_csk_ca(sk);
    // Arm at retransmit time, before the window is exhausted. Prefer
    // a run of losses or a hole that has already blocked several ACKs.
    // Once a copy is followed by DSACK, leave this socket to Linux.
    if (ca->repair_sent && ca->repair_dsack != (u16)tp->dsack_dups)
        return NF_ACCEPT;
    if (!tp->snd_wnd || tp->snd_nxt - tp->snd_una < tp->snd_wnd / 2 ||
        (tp->lost_out < 2 && (u32)(tp->tcp_mstamp - ca->progress_us) < (tp->srtt_us >> 5)))
        return NF_ACCEPT;
    if (seq != tp->snd_una || !tp->sacked_out || ca->last_una != seq ||
        ca->repaired || tp->rack.dsack_seen || tp->rack.reo_wnd_steps > 1 ||
        !tp->srtt_us || (tp->srtt_us >> 3) > 500000)
        return NF_ACCEPT;
    if (ca->replaying || !before(seq, tp->snd_nxt) || after(seq + len, tp->snd_nxt) ||
        before(seq, tp->snd_una) || !tp->lost_out || congested(tp) ||
        ca->credit < len * 32 || len > tp->mss_cache)
        return NF_ACCEPT;

    if (atomic_inc_return(&pending) > 256)
        goto skip;
    r = kmalloc(sizeof(*r), GFP_ATOMIC);
    if (!r)
        goto skip;
    skb_dst_force(skb);
    r->copy = skb_dst(skb) ? skb_copy(skb, GFP_ATOMIC) : NULL;
    if (!r->copy || !refcount_inc_not_zero(&sk->sk_refcnt))
    {
        kfree_skb(r->copy);
        kfree(r);
        goto skip;
    }
    ca->repaired = 1;
    ca->credit -= len * 32;
    r->seq = seq;
    r->sk = sk;
    atomic_inc(&candidates);
    r->dsack = tp->dsack_dups;
    r->sent_us = max_t(u64, tp->tcp_mstamp, div_u64(tp->tcp_wstamp_ns, NSEC_PER_USEC));
    r->wait_us = max_t(u32, 10000, (tp->srtt_us >> 3) + max_t(u32, 4000, tp->srtt_us >> 6));
    r->deadline = jiffies + usecs_to_jiffies(r->wait_us + 15000);
    INIT_WORK(&r->work, send_repair);
    queue_work(repair_wq, &r->work);
    return NF_ACCEPT;
skip:
    atomic_dec(&pending);
    return NF_ACCEPT;
}

static const struct nf_hook_ops repair_hook = {
    .hook = protect_retransmit,
    .pf = NFPROTO_IPV4,
    .hooknum = NF_INET_LOCAL_OUT,
    .priority = NF_IP_PRI_FIRST,
};

static int install_hook(struct net *net)
{
    return nf_register_net_hook(net, &repair_hook);
}

static void remove_hook(struct net *net)
{
    nf_unregister_net_hook(net, &repair_hook);
}

static struct pernet_operations repair_net = {.init = install_hook, .exit = remove_hook};

int brutal_repair_init(void)
{
    int ret;

    if (!redundancy)
        return 0;
    repair_wq = alloc_workqueue("brutal_repair", WQ_UNBOUND, 32);
    if (!repair_wq)
        return -ENOMEM;
    ret = register_pernet_subsys(&repair_net);
    if (ret)
        destroy_workqueue(repair_wq);
    return ret;
}

void brutal_repair_exit(void)
{
    if (redundancy)
    {
        unregister_pernet_subsys(&repair_net);
        synchronize_net();
        destroy_workqueue(repair_wq);
    }
}
#else
int brutal_repair_init(void)
{
    return redundancy ? -EOPNOTSUPP : 0;
}
void brutal_repair_exit(void)
{
}
#endif
