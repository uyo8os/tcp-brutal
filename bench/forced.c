// SPDX-License-Identifier: GPL-2.0
// Isolated one-flow guest only, never built into the DKMS module.
// Deliberately lose selected first head retries after TCP builds the packet.
// Count ACK movement following a replay before any further native retry.
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <net/tcp.h>
#include "brutal.h"

static u32 previous, eligible, missing, copy_seq, dropped, matched, advanced, superseded, extra;
static bool seen, lost, waiting;
static DEFINE_SPINLOCK(lock);

#ifdef MEASURE_RETRY
// Stop at the next native transmission of the same head. Neither this
// observer nor the production module has access to the Netem outcome.
struct timing {
    u64 sent, retry;
    u32 seq, srtt, before_steps, after_steps, pending, newer, window, delta_dsack, dsack;
};
static struct timing events[32];
static u32 tracked;
static int timing_show(char *buf, const struct kernel_param *kp)
{
    int n = 0, i;
    spin_lock_bh(&lock);
    for (i=0; i<tracked; i++) {
        struct timing *e = &events[i];
        n += scnprintf(buf+n, PAGE_SIZE-n, "WINDOW %u %llu %llu %u %u %u %u %u %u %u\n",
            e->seq, e->sent, e->retry, e->srtt, e->before_steps, e->after_steps, e->pending,
            e->newer, e->window, e->delta_dsack);
    }
    spin_unlock_bh(&lock);
    return n;
}
static const struct kernel_param_ops timing_ops = {.get = timing_show};
module_param_cb(timing, &timing_ops, NULL, 0444);
#endif

static int show(char *buf, const struct kernel_param *kp)
{
    int n;
    spin_lock_bh(&lock);
    n = scnprintf(buf, PAGE_SIZE, "%u %u %u %u %u %u %u\n", eligible, dropped, matched,
                  advanced, superseded, extra, (unsigned int)waiting);
    spin_unlock_bh(&lock);
    return n;
}
static const struct kernel_param_ops ops = {.get = show};
module_param_cb(results, &ops, NULL, 0444);

static unsigned int output(void *priv, struct sk_buff *skb, const struct nf_hook_state *state)
{
    struct sock *sk = state->sk;
    struct tcp_sock *tp;
    const struct tcphdr *th;
    struct brutal *ca;
    bool drop = false;
    u32 seq;

    if (!sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
        sk->sk_family != AF_INET || sk->sk_state != TCP_ESTABLISHED || sk->sk_num != 9021 ||
        inet_sk(sk)->inet_saddr != htonl(0x0a590001) || strcmp(inet_csk(sk)->icsk_ca_ops->name, "brutal"))
        return NF_ACCEPT;
    tp = tcp_sk(sk);
    ca = inet_csk_ca(sk);
    th = tcp_hdr(skb);
    if (skb_transport_offset(skb)+sizeof(*th)>skb_headlen(skb) || th->doff < 5 || th->syn || th->fin ||
        th->rst || skb_transport_offset(skb)+th->doff*4 >= skb->len)
        return NF_ACCEPT;
    seq = ntohl(th->seq);
    spin_lock_bh(&lock);
    if (waiting && after(tp->snd_una,copy_seq)) {
        advanced++;
        waiting = false;
    }
    if (lost && after(tp->snd_una,missing))
        lost = false;
    if (ca->replaying) {
        if (lost && seq == missing) {
            matched++;
            copy_seq = seq;
            waiting = true;
            lost = false;
        } else extra++;
    } else if (seq == tp->snd_una && before(seq,tp->snd_nxt)) {
#ifdef MEASURE_RETRY
        if (tracked) {
            struct timing *e = &events[tracked-1];
            if (!e->retry && e->seq == seq) {
                e->retry = ktime_get_ns()/1000;
                e->after_steps = tp->rack.reo_wnd_steps;
                e->pending = inet_csk(sk)->icsk_pending;
                e->newer = tp->rack.mstamp >= e->sent;
                e->delta_dsack = tp->dsack_dups - e->dsack;
            }
        }
#endif
        if (waiting && seq == copy_seq) {
            superseded++;
            waiting = false;
        }
        lost = false;
        if (!seen || previous != seq) {
            seen = true;
            previous = seq;
            if (tp->sacked_out >= 8 && !skb_is_gso(skb) && (++eligible % 4) == 0) {
                missing = seq;
                lost = drop = true;
                dropped++;
#ifdef MEASURE_RETRY
                if (tracked < ARRAY_SIZE(events))
                    events[tracked++] = (struct timing){
                        .seq = seq, .sent = ktime_get_ns()/1000, .srtt = tp->srtt_us >> 3,
                        .before_steps = tp->rack.reo_wnd_steps, .dsack = tp->dsack_dups,
                        .window = tp->snd_nxt - tp->snd_una >= tp->snd_wnd / 4 };
#endif
            }
        }
    }
    spin_unlock_bh(&lock);
    if (drop) {
        consume_skb(skb);
        return NF_STOLEN;
    }
    return NF_ACCEPT;
}
static const struct nf_hook_ops hook = {
    .hook = output, .pf = NFPROTO_IPV4, .hooknum = NF_INET_LOCAL_OUT, .priority = NF_IP_PRI_FIRST + 2,
};
static int attach_net(struct net *net) { return nf_register_net_hook(net, &hook); }
static void detach_net(struct net *net) { nf_unregister_net_hook(net, &hook); }
static struct pernet_operations nets = {.init = attach_net, .exit = detach_net};
static int __init start(void) { return register_pernet_subsys(&nets); }
static void __exit stop(void) { unregister_pernet_subsys(&nets); synchronize_net(); }
module_init(start);
module_exit(stop);
MODULE_LICENSE("GPL");
