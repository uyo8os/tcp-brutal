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

static int copies_get(char *buf, const struct kernel_param *kp)
{
    return scnprintf(buf, PAGE_SIZE, "%d\n", atomic_read(&copies));
}

static const struct kernel_param_ops stats_ops = {.get = copies_get};
module_param_cb(copies, &stats_ops, NULL, 0444);

struct repair
{
    struct work_struct work;
    struct sock *sk;
    struct sk_buff *copy;
    u32 seq;
    unsigned long deadline;
};

static bool congested(const struct tcp_sock *tp)
{
    u32 base = tcp_min_rtt(tp);

    return base == ~0U || (tp->srtt_us >> 3) > base + max_t(u32, 4000, base / 10);
}

static void send_repair(struct work_struct *work)
{
    struct repair *r = container_of(work, struct repair, work);
    struct sock *sk = r->sk;
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *ca = inet_csk_ca(sk);

    // Space the duplicate out of the original burst. Never sleep in the TCP path.
    usleep_range(2000, 3000);
    lock_sock(sk);
    if (sk->sk_state == TCP_ESTABLISHED && inet_csk(sk)->icsk_ca_ops == &tcp_brutal_ops &&
        !time_after(jiffies, r->deadline) && !congested(tp) &&
        r->seq == tp->snd_una && tp->sacked_out && before(r->seq, tp->snd_nxt) &&
        skb_dst(r->copy) && skb_dst(r->copy) == __sk_dst_get(sk) && READ_ONCE(skb_dst(r->copy)->obsolete) <= 0)
    {
        int status;

        // Account the skb to the original socket and traverse LOCAL_OUT again.
        // The socket lock serializes this guard with ordinary data sends.
        skb_set_owner_w(r->copy, sk);
        ca->replaying = 1;
        status = ip_local_out(sock_net(sk), sk, r->copy);
        if (net_xmit_eval(status) == 0)
            atomic_inc(&copies);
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
    // A high loss count alone is a poor selector on a high-BDP path.
    // Require a full RTT without cumulative progress at this exact hole.
    if (seq != tp->snd_una || !tp->sacked_out || ca->last_una != seq ||
        ca->repaired || !ca->progress_us ||
        (u32)(tp->tcp_mstamp - ca->progress_us) < max_t(u32, 10000, tp->srtt_us >> 3))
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
    r->deadline = jiffies + msecs_to_jiffies(12);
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
