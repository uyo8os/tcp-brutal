// SPDX-License-Identifier: GPL-2.0
// Guest only. Match the tracepoint prototypes in the guest headers.
#include <linux/module.h>
#include <linux/tracepoint.h>
#include <net/tcp.h>
#include <trace/events/tcp.h>

struct record {
    u32 samples, peak, raised, rises, last, native, head, repeats, failures;
    u32 una, dsack, longest, seq, steps, sacked, retries, worst_retries;
    u64 since, start, rack_us, native_us, worst_native;
    u32 rack_seq;
};
struct native_event { u64 at, rack; u32 seq, end, steps, dsack, rto; };
#if defined(OBSERVER_48)
static struct native_event events[48];
static struct record flows[48];
#elif defined(OBSERVER_32)
static struct native_event events[32];
static struct record flows[32];
#elif defined(OBSERVER_24)
static struct native_event events[24];
static struct record flows[24];
#else
static struct native_event events[8];
static struct record flows[8];
#endif
static DEFINE_SPINLOCK(guard);
static struct tracepoint *rt, *probe;

static struct record *match(const struct sock *sk)
{
    unsigned int i = sk->sk_num - 9021;
    if (i >= ARRAY_SIZE(flows) || sk->sk_family != AF_INET ||
        inet_sk(sk)->inet_saddr != htonl(0x0a590001) || sk->sk_state != TCP_ESTABLISHED)
        return NULL;
    return &flows[i];
}
static void sample(struct record *f, const struct tcp_sock *tp, u64 now)
{
    u32 steps = tp->rack.reo_wnd_steps;
    f->samples++;
    f->peak = max(f->peak, steps);
    f->raised += steps > 1;
    f->rises += steps > 1 && steps > f->last;
    f->last = steps;
    f->dsack = tp->dsack_dups;
    if (!f->since || f->una != tp->snd_una) {
        f->since = now;
        f->una = tp->snd_una;
        f->retries = 0;
        f->native_us = 0;
    }
    if (now - f->since > f->longest) {
        f->longest = now - f->since;
        f->start = f->since;
        f->seq = f->una;
        f->steps = steps;
        f->sacked = tp->sacked_out;
        f->worst_retries = f->retries;
        f->rack_us = tp->rack.mstamp;
        f->rack_seq = tp->rack.end_seq;
        f->worst_native = f->native_us;
    }
}
static void retry(void *ctx, const struct sock *sk, const struct sk_buff *skb, int err)
{
    struct record *f = match(sk);
    if (!f) return;
    spin_lock_bh(&guard);
    if (err) f->failures++;
    else {
        f->native++;
        if (TCP_SKB_CB(skb)->seq == tcp_sk(sk)->snd_una) {
            u64 now = ktime_get_ns() / 1000;
            sample(f, tcp_sk(sk), now);
            f->head++;
            f->repeats += f->retries != 0;
            f->retries++;
            f->native_us = now;
            if (f->retries > 1 || !events[f-flows].at)
                events[f-flows] = (struct native_event){now, tcp_sk(sk)->rack.mstamp,
                    tcp_sk(sk)->snd_una, tcp_sk(sk)->rack.end_seq, tcp_sk(sk)->rack.reo_wnd_steps,
                    tcp_sk(sk)->dsack_dups, inet_csk(sk)->icsk_retransmits};
        }
    }
    spin_unlock_bh(&guard);
}
static void ack(void *ctx, struct sock *sk, const struct sk_buff *skb)
{
    struct record *f = match(sk);
    if (!f) return;
    spin_lock_bh(&guard);
    sample(f, tcp_sk(sk), ktime_get_ns() / 1000);
    spin_unlock_bh(&guard);
}
static int show(char *buf, const struct kernel_param *kp)
{
    int n = 0, i;
#if defined(OBSERVER_48)
    int start = kp->arg == flows ? 12 : (kp->arg == events ? 24 : (kp->arg ? 36 : 0));
    for (i=start; i<ARRAY_SIZE(flows) && i<start+12; i++) {
#elif defined(OBSERVER_32)
    int start = kp->arg == flows ? 12 : (kp->arg ? 24 : 0);
    for (i=start; i<ARRAY_SIZE(flows) && i<start+12; i++) {
#elif defined(OBSERVER_24)
    // Keep each sysfs read below PAGE_SIZE even with 24 full records.
    int start = kp->arg ? 12 : 0;
    for (i=start; i<ARRAY_SIZE(flows) && i<start+12; i++) {
#else
    for (i=0; i<ARRAY_SIZE(flows); i++) {
#endif
        struct record v;
        struct native_event e;
        spin_lock_bh(&guard);
        v = flows[i]; e = events[i];
        spin_unlock_bh(&guard);
        if (e.at)
            n += scnprintf(buf+n, PAGE_SIZE-n, "RETRY %d %llu %llu %u %u %u %u %u\n",
                i+1,e.at,e.rack,e.seq,e.end,e.steps,e.dsack,e.rto);
        if (v.samples)
            n += scnprintf(buf+n, PAGE_SIZE-n,
                "TRACE %d %u %u %u %u %u %u %u %u %u %llu %u %u %u %u %u %llu %llu %u\n",
                i+1,v.samples,v.peak,v.raised,v.rises,v.native,v.head,v.repeats,v.failures,v.dsack,
                v.start,v.longest,v.seq,v.steps,v.sacked,v.worst_retries,v.worst_native,v.rack_us,v.rack_seq);
    }
    return n;
}
static const struct kernel_param_ops ops = {.get = show};
module_param_cb(records, &ops, NULL, 0444);
#ifdef OBSERVER_48
module_param_cb(end_records, &ops, &flows[36], 0444);
#endif
#if defined(OBSERVER_32) || defined(OBSERVER_48)
module_param_cb(last_records, &ops, events, 0444);
#endif
#if defined(OBSERVER_24) || defined(OBSERVER_32) || defined(OBSERVER_48)
module_param_cb(tail_records, &ops, flows, 0444);
#endif
static void locate(struct tracepoint *t, void *data)
{
    if (!strcmp(t->name,"tcp_retransmit_skb")) rt=t;
    if (!strcmp(t->name,"tcp_probe")) probe=t;
}
static int __init begin(void)
{
    int err;
    check_trace_callback_type_tcp_retransmit_skb(retry);
    check_trace_callback_type_tcp_probe(ack);
    for_each_kernel_tracepoint(locate,NULL);
    if (!rt || !probe) return -ENOENT;
    err=tracepoint_probe_register(rt,retry,NULL);
    if (err) return err;
    err=tracepoint_probe_register(probe,ack,NULL);
    if (err) {
        tracepoint_probe_unregister(rt,retry,NULL);
        tracepoint_synchronize_unregister();
    }
    return err;
}
static void __exit finish(void)
{
    tracepoint_probe_unregister(probe,ack,NULL);
    tracepoint_probe_unregister(rt,retry,NULL);
    tracepoint_synchronize_unregister();
}
module_init(begin);
module_exit(finish);
MODULE_LICENSE("GPL");
