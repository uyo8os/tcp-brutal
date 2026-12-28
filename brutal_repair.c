// SPDX-License-Identifier: GPL-2.0
// Optional IPv4 repair of retransmissions. Never retain a pointer into
// TCP's retransmit queue. The copy owns all packet data and a route ref.
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <linux/workqueue.h>
#include <net/ip.h>
#include "brutal.h"

static DEFINE_MUTEX(inspect_lock);
static bool confirm_rto;
module_param(confirm_rto, bool, 0444);
MODULE_PARM_DESC(confirm_rto, "Allow one twice-confirmed rescue after repeated RTO despite historical reordering");

// Hooks and the watchdog are shared, but neither policy enables the other.
static bool repair_active;
static bool redundancy;
module_param(redundancy, bool, 0444);
MODULE_PARM_DESC(redundancy, "Protect selected IPv4 retransmits (experimental, default off)");

#if IS_ENABLED(CONFIG_NETFILTER)
static LIST_HEAD(watches);
static DEFINE_SPINLOCK(watch_lock);
static void scan(struct work_struct *work);
static DECLARE_DELAYED_WORK(watchdog, scan);
static atomic_t emergencies = ATOMIC_INIT(0);
static atomic_t sparse_skips = ATOMIC_INIT(0);
static atomic_t backoff_skips = ATOMIC_INIT(0);
static atomic_t early_acks = ATOMIC_INIT(0);
static atomic_t retreats = ATOMIC_INIT(0);
static atomic_t relaxations = ATOMIC_INIT(0);
static atomic_t head_retries = ATOMIC_INIT(0);
static atomic_t head_acked = ATOMIC_INIT(0);
static atomic_t head_dsacks = ATOMIC_INIT(0);
static atomic_t head_deferred = ATOMIC_INIT(0);
static atomic_t head_replaced = ATOMIC_INIT(0);
static atomic_t head_stalls = ATOMIC_INIT(0);
static atomic_t head_copies = ATOMIC_INIT(0);
static atomic_t rack_skips = ATOMIC_INIT(0);
static atomic_t watch_skips = ATOMIC_INIT(0);
static atomic_t probes = ATOMIC_INIT(0);
static atomic_t stalls = ATOMIC_INIT(0);
static atomic_t rescues = ATOMIC_INIT(0);
static atomic_t pending = ATOMIC_INIT(0);
static atomic_t copies = ATOMIC_INIT(0);
static atomic_t candidates = ATOMIC_INIT(0);

static int copies_get(char *buf, const struct kernel_param *kp)
{
    return scnprintf(buf, PAGE_SIZE, "%d\n", atomic_read((atomic_t *)kp->arg));
}

static const struct kernel_param_ops stats_ops = {.get = copies_get};
module_param_cb(pending, &stats_ops, &pending, 0444);
module_param_cb(emergencies, &stats_ops, &emergencies, 0444);
module_param_cb(sparse_skips, &stats_ops, &sparse_skips, 0444);
module_param_cb(backoff_skips, &stats_ops, &backoff_skips, 0444);
module_param_cb(early_acks, &stats_ops, &early_acks, 0444);
module_param_cb(retreats, &stats_ops, &retreats, 0444);
module_param_cb(relaxations, &stats_ops, &relaxations, 0444);
module_param_cb(head_retries, &stats_ops, &head_retries, 0444);
module_param_cb(head_acked, &stats_ops, &head_acked, 0444);
module_param_cb(head_dsacks, &stats_ops, &head_dsacks, 0444);
module_param_cb(head_deferred, &stats_ops, &head_deferred, 0444);
module_param_cb(head_replaced, &stats_ops, &head_replaced, 0444);
module_param_cb(head_stalls, &stats_ops, &head_stalls, 0444);
module_param_cb(head_copies, &stats_ops, &head_copies, 0444);
module_param_cb(rack_skips, &stats_ops, &rack_skips, 0444);
module_param_cb(watch_skips, &stats_ops, &watch_skips, 0444);
module_param_cb(probes, &stats_ops, &probes, 0444);
module_param_cb(stalls, &stats_ops, &stalls, 0444);
module_param_cb(rescues, &stats_ops, &rescues, 0444);
module_param_cb(copies, &stats_ops, &copies, 0444);
module_param_cb(candidates, &stats_ops, &candidates, 0444);

struct repair
{
    struct list_head node;
    struct sock *sk;
    struct sk_buff *copy;
    u64 sent_us, acked;
    u32 una, delivered, dsack, seq, last_dsack;
    unsigned long idle, progress, due, expiry, cooldown;
    u32 segs_in;
    u8 attempts, probes;
    bool waiting, confirmed_once;
    u8 initial_reo;
    unsigned long confirm_after;
    bool stalled;
    unsigned long una_at, sack_at, next_head;
    u32 sacked, new_sacks;
    u8 sack_samples;
    bool blocked;
    bool feedback, retried, yielded, counted;
    u8 native_count;
    u32 native_seq;
    unsigned long native_at;
    u16 repeated, deep;
    u8 penalty, rack_steps;
    unsigned long next_emergency;
    unsigned long resume_at, decay_at, early_until;
    bool penalized;
    u32 feedback_seq, feedback_dsack;
    unsigned long feedback_until;
    bool audited;
    u32 candidate;
    u8 held;
};

// Both callers hold the socket lock. Never carry a previous hole's
// policy into a new cumulative ACK interval between scanner ticks.
bool brutal_head_blocked(const struct brutal *ca, const struct tcp_sock *tp)
{
    const struct repair *r = ca->watch;

    return r && r->blocked && r->una == tp->snd_una && tp->sacked_out &&
           time_before(jiffies, r->sack_at + usecs_to_jiffies(clamp_t(u32, tp->srtt_us >> 4, 20000, 250000)));
}

// delivered includes SACKed packets. Require growth of the SACK scoreboard
// with a stationary cumulative ACK, on separate scans. Old SACK blocks,
// repeated duplicate ACKs and a shrinking scoreboard are not progress.
static void sample_head(struct repair *r, const struct tcp_sock *tp, u32 rtt)
{
    u32 sacked = tp->sacked_out;

    if (r->una != tp->snd_una || !sacked)
    {
        r->una_at = jiffies;
        r->new_sacks = 0;
        r->sack_samples = 0;
        r->blocked = false;
    }
    else if (sacked > r->sacked && tp->delivered != r->delivered)
    {
        u32 delta = min_t(u32, sacked - r->sacked, tp->delivered - r->delivered);

        r->sack_at = jiffies;
        r->new_sacks += min_t(u32, 8 - r->new_sacks, delta);
        if (r->sack_samples < 2)
            r->sack_samples++;
        if (!r->blocked && r->sack_samples == 2 && r->new_sacks >= 8 &&
            time_after_eq(jiffies, r->una_at + usecs_to_jiffies(rtt * 3 / 4)))
        {
            r->blocked = true;
            atomic_inc(&head_stalls);
        }
    }
    r->sacked = sacked;
}

// Only the same SACK-proven hole may bridge the quiet interval before
// the normal no-delivery watchdog fires. Never extend pacing intervention.
static bool repair_head(const struct repair *r, const struct tcp_sock *tp, u32 rtt)
{
    return r->blocked && r->una == tp->snd_una && tp->sacked_out >= 8 &&
           time_before(jiffies, r->sack_at + usecs_to_jiffies(rtt + rtt / 4));
}

// Count distinct native attempts, never duplicate hook calls or copies.
// The head can survive an idle interval between SACK bursts.
static void note_native(struct repair *r, u32 seq, u32 rtt)
{
    if (!r->native_count || r->native_seq != seq ||
        time_after(jiffies, r->native_at + usecs_to_jiffies(4 * rtt)))
    {
        if (time_after(jiffies, r->native_at + usecs_to_jiffies(32 * rtt)))
            r->repeated = r->deep = 0;
        r->repeated <<= 1;
        r->deep <<= 1;
        r->native_seq = seq;
        r->native_count = 1;
        r->native_at = jiffies;
    }
    else if (time_after_eq(jiffies, r->native_at + usecs_to_jiffies(rtt / 2)))
    {
        if (r->native_count < 3)
            r->native_count++;
        r->repeated |= 1;
        if (r->native_count >= 3)
            r->deep |= 1;
        r->native_at = jiffies;
    }
}

static bool repeat_ready(const struct repair *r, const struct tcp_sock *tp, bool shared)
{
    return r->native_seq == tp->snd_una && r->native_count >= (shared ? 3 : 2) &&
           tp->sacked_out >= 32 && tp->snd_nxt - tp->snd_una >= tp->snd_wnd / 4;
}

// Ignore the current head when deciding whether losses are clustered.
// One long-lived hole must never qualify itself for speculative repair.
static bool clustered(const struct repair *r)
{
    unsigned int n = hweight16(r->repeated >> 1);

    return n >= 4 || (n >= 2 && (r->deep >> 1));
}

// Never let a single hole qualify itself. Shared groups see many more
// unrelated repeats, so require two earlier deep holes there.
static bool severe_history(const struct repair *r, bool shared)
{
    if (shared)
        return hweight16(r->deep >> 1) >= 2;
    // Three spaced retries on this exact head suffice even on a new flow.
    // Two spaced attempts plus sustained, independent SACK progress
    // qualify only on this same blocked head. Keep shared history strict.
    return clustered(r) || r->native_count >= 3 ||
           (r->native_count >= 2 && r->blocked && r->una == r->native_seq &&
            r->sack_samples >= 2 && r->sacked >= 64 && !r->penalty);
}

static void quiet_down(struct repair *r, u32 rtt)
{
    if (r->penalty < 3)
        r->penalty++;
    r->resume_at = jiffies + usecs_to_jiffies((16U << r->penalty) * rtt);
    r->decay_at = r->resume_at + usecs_to_jiffies(32 * rtt);
    atomic_inc(&retreats);
}

static void update_penalty(struct repair *r, const struct tcp_sock *tp, u32 rtt)
{
    // dsack_dups is socket-wide, with no sequence range. Never charge a
    // historical duplicate to a new head. One early ACK per copy is a
    // stronger negative signal, but still cannot prove which packet won.
    bool recent = r->feedback && !r->penalized && time_before(jiffies, r->feedback_until);
    bool early = recent && after(tp->snd_una, r->feedback_seq) && time_before(jiffies, r->early_until);
    bool reorder = tp->rack.reo_wnd_steps > 1 && tp->rack.reo_wnd_steps > r->rack_steps;

    r->rack_steps = tp->rack.reo_wnd_steps;
    if (early)
        atomic_inc(&early_acks);
    if (early || (recent && reorder && tp->dsack_dups != r->feedback_dsack &&
                  after(tp->snd_una, r->feedback_seq)))
    {
        if (!r->penalty || time_after_eq(jiffies, r->resume_at))
            quiet_down(r, rtt);
        r->penalized = true;
    }
    else if (r->penalty && time_after_eq(jiffies, r->decay_at))
    {
        r->penalty--;
        r->decay_at = jiffies + usecs_to_jiffies(32 * rtt);
        atomic_inc(&relaxations);
    }
}

// A REO timer is an explicit decision by RACK to wait for reordering.
// Never compete with it or with a pending native tail loss probe.
static bool native_pending(const struct sock *sk)
{
    u8 pending_timer = inet_csk(sk)->icsk_pending;

    return pending_timer == ICSK_TIME_REO_TIMEOUT || pending_timer == ICSK_TIME_LOSS_PROBE;
}

static bool congested(const struct tcp_sock *tp)
{
    u32 base = tcp_min_rtt(tp);

    return base == ~0U || (tp->srtt_us >> 3) > base + max_t(u32, 4000, base / 10);
}

// Each terminal decision is charged once. A wait is counted on entry,
// not every scanner tick. Trace repeated heads only on explicit request.
static unsigned int audit;
module_param(audit, uint, 0400);
MODULE_PARM_DESC(audit, "Nonzero diagnostic run ID logs repeated head decisions including port/sequence");

enum decision
{
    D_first_retry,
    D_zero_window,
    D_aggregate,
    D_oversize,
    D_no_rtt,
    D_high_rtt,
    D_hole_budget,
    D_byte_budget,
    D_shared_depth,
    D_sparse_history,
    D_queue_delay,
    D_dsack_live,
    D_rack_window,
    D_cooldown,
    D_little_sack,
    D_no_loss,
    D_little_flight,
    D_no_route,
    D_allocation,
    D_replaced,
    D_advanced,
    D_expired,
    D_history_wait,
    D_spacing_wait,
    D_age_wait,
    D_ack_wait,
    D_delay_wait,
    D_reo_wait,
    D_tlp_wait,
    D_no_head,
    D_different_head,
    D_sacked,
    D_newer_retry,
    D_peer_data,
    D_route_change,
    D_route_stale,
    D_not_retrans,
    D_repeated_copy,
    D_rack_newer,
    D_dsack_changed,
    D_probe_limit,
    D_probe_alloc,
    D_probe_options,
    D_probe_output,
    D_probe_sent,
    D_confirm_required,
    D_copy_output,
    D_sent,
    D_closed,
    D_count
};
static const char *const decision_name[D_count] = {
    [D_first_retry] = "first_retry",
    [D_zero_window] = "zero_window",
    [D_aggregate] = "aggregate",
    [D_oversize] = "oversize",
    [D_no_rtt] = "no_rtt",
    [D_high_rtt] = "high_rtt",
    [D_hole_budget] = "hole_budget",
    [D_byte_budget] = "byte_budget",
    [D_shared_depth] = "shared_depth",
    [D_sparse_history] = "sparse_history",
    [D_queue_delay] = "queue_delay",
    [D_dsack_live] = "dsack_live",
    [D_rack_window] = "rack_window",
    [D_cooldown] = "cooldown",
    [D_little_sack] = "little_sack",
    [D_no_loss] = "no_loss",
    [D_little_flight] = "little_flight",
    [D_no_route] = "no_route",
    [D_allocation] = "allocation",
    [D_replaced] = "replaced",
    [D_advanced] = "advanced",
    [D_expired] = "expired",
    [D_history_wait] = "history_wait",
    [D_spacing_wait] = "spacing_wait",
    [D_age_wait] = "age_wait",
    [D_ack_wait] = "ack_wait",
    [D_delay_wait] = "delay_wait",
    [D_reo_wait] = "reo_wait",
    [D_tlp_wait] = "tlp_wait",
    [D_no_head] = "no_head",
    [D_different_head] = "different_head",
    [D_sacked] = "sacked",
    [D_newer_retry] = "newer_retry",
    [D_peer_data] = "peer_data",
    [D_route_change] = "route_change",
    [D_route_stale] = "route_stale",
    [D_not_retrans] = "not_retrans",
    [D_repeated_copy] = "repeated_copy",
    [D_rack_newer] = "rack_newer",
    [D_dsack_changed] = "dsack_changed",
    [D_probe_limit] = "probe_limit",
    [D_probe_alloc] = "probe_alloc",
    [D_probe_options] = "probe_options",
    [D_probe_output] = "probe_output",
    [D_probe_sent] = "probe_sent",
    [D_confirm_required] = "confirm_required",
    [D_copy_output] = "copy_output",
    [D_sent] = "sent",
    [D_closed] = "closed",
};
static atomic64_t decisions[D_count];
static DEFINE_PER_CPU(atomic64_t, first_retries);

static int decision_get(char *buf, const struct kernel_param *kp)
{
    int i, cpu, n = 0;
    s64 first = 0;

    for_each_possible_cpu(cpu)
        first += atomic64_read(&per_cpu(first_retries, cpu));

    for (i = 0; i < D_count; i++)
        n += scnprintf(buf + n, PAGE_SIZE - n, "%s=%lld\n", decision_name[i], i == D_first_retry ? first : atomic64_read(&decisions[i]));
    return n;
}

static const struct kernel_param_ops decision_ops = {.get = decision_get};
module_param_cb(decisions, &decision_ops, NULL, 0444);

static void record_decision(struct repair *r, enum decision why)
{
    struct sock *sk = r->sk;

    if (why == D_first_retry)
        atomic64_inc(raw_cpu_ptr(&first_retries));
    else
        atomic64_inc(&decisions[why]);
    if (audit && (r->audited || inet_csk(sk)->icsk_retransmits))
        pr_info("BR12 %u %llu %u %u %u %u %u %s\n", audit, div_u64(ktime_get_ns(), NSEC_PER_USEC),
                sk->sk_num, r->candidate, r->native_seq, r->native_count, inet_csk(sk)->icsk_retransmits,
                decision_name[why]);
}

static void postpone(struct repair *r, enum decision why)
{
    if (r->held != why + 1)
        record_decision(r, why);
    r->held = why + 1;
}

static void discard_copy(struct repair *r, enum decision why)
{
    record_decision(r, why);
    kfree_skb(r->copy);
    r->copy = NULL;
}

static unsigned int decline(struct repair *r, enum decision why)
{
    record_decision(r, why);
    return NF_ACCEPT;
}

// During RTO backoff the payload may already have arrived. Ask for a
// current cumulative ACK first, using TCP keepalive sequence semantics.
// Never truncate an authenticated TCP option or a segment carrying SACK.
static enum decision ask_peer(struct repair *r, struct brutal *ca)
{
    struct sock *sk = r->sk;
    struct sk_buff *skb = skb_copy(r->copy, GFP_ATOMIC);
    struct tcphdr *th;
    struct iphdr *iph;
    unsigned int len;
    int status;

    if (!skb)
        return D_probe_alloc;
    th = tcp_hdr(skb);
    len = th->doff * 4;
    if (len != sizeof(*th) &&
        (len != sizeof(*th) + TCPOLEN_TSTAMP_ALIGNED ||
         ntohl(((const __be32 *)(th + 1))[0]) != 0x0101080a))
    {
        kfree_skb(skb);
        return D_probe_options;
    }
    skb_trim(skb, skb_transport_offset(skb) + len);
    iph = ip_hdr(skb);
    th->seq = htonl(r->seq - 1);
    th->psh = th->cwr = th->ece = 0;
    skb->ip_summed = CHECKSUM_NONE;
    th->check = 0;
    th->check = tcp_v4_check(len, iph->saddr, iph->daddr, csum_partial(th, len, 0));
    skb_set_owner_w(skb, sk);
    ca->replaying = 1;
    status = ip_local_out(sock_net(sk), sk, skb);
    ca->replaying = 0;
    if (net_xmit_eval(status) != 0)
        return D_probe_output;
    atomic_inc(&probes);
    return D_probe_sent;
}

// Called under the socket lock. Use wall-clock ticks, not tcp_mstamp,
// which may not advance at all during an ACK outage.
static void inspect(struct repair *r, struct brutal *ca, struct tcp_sock *tp)
{
    struct sock *sk = r->sk;
    struct sk_buff *skb = r->copy;
    const struct sk_buff *head;
    u32 rtt = clamp_t(u32, tp->srtt_us >> 3, 20000, 500000);
    int status;
    bool timeout = inet_csk(sk)->icsk_retransmits != 0;
    bool hol, urgent, ordinary;
    bool shared = ca->group && READ_ONCE(ca->group->members) > 1;

    sample_head(r, tp, rtt);
    update_penalty(r, tp, rtt);
    if (r->feedback)
    {
        // A subsequent ACK is only correlation. The native retry may
        // have arrived even when the copy was accepted by ip_local_out.
        if (time_after_eq(jiffies, r->feedback_until))
            r->feedback = false;
        else if (tp->dsack_dups != r->feedback_dsack)
        {
            atomic_inc(&head_dsacks);
            r->feedback = false;
        }
        else if (after(tp->snd_una, r->feedback_seq))
        {
            if (!r->retried)
                atomic_inc(&head_acked);
            r->retried = true;
        }
    }
    if (r->una != tp->snd_una || r->delivered != tp->delivered)
    {
        if (r->una != tp->snd_una)
        {
            r->attempts = 0;
            r->probes = 0;
        }
        r->una = tp->snd_una;
        r->delivered = tp->delivered;
        r->progress = jiffies;
        r->stalled = false;
        r->confirmed_once = false;
        r->waiting = false;
    }
    if (r->last_dsack != tp->dsack_dups)
    {
        // Briefly observe any DSACK without extending the ordinary penalty.
        r->cooldown = jiffies + usecs_to_jiffies(rtt);
        r->last_dsack = tp->dsack_dups;
    }
    if (!r->stalled && time_after_eq(jiffies, r->progress + usecs_to_jiffies(rtt + rtt / 4)))
    {
        r->stalled = true;
        atomic_inc(&stalls);
    }
    if (!skb)
        return;
    if (r->seq != tp->snd_una)
        return discard_copy(r, D_advanced);
    if (time_after(jiffies, r->expiry))
        return discard_copy(r, D_expired);
    // Recheck queued candidates after a live switch, before probing or sending.
    if (!redundancy && (!timeout || tp->rack.reo_wnd_steps <= 1))
        return discard_copy(r, D_confirm_required);
    hol = !timeout && repeat_ready(r, tp, shared) && severe_history(r, shared);
    ordinary = hol && !shared && clustered(r) && repair_head(r, tp, rtt) &&
               (!r->penalty || time_after_eq(jiffies, r->resume_at)) && time_after_eq(jiffies, r->next_head);
    // A deep retry alone is common in a large group. Require evidence
    // from earlier holes too. Only silent RTO recovery may ignore history.
    urgent = hol && !ordinary && (r->blocked || r->stalled || r->native_count >= 3) &&
             time_after_eq(jiffies, r->una_at + usecs_to_jiffies(shared ? 5 * rtt / 2 : 3 * rtt / 2)) &&
             time_after_eq(jiffies, r->next_emergency);
    if (hol && !urgent && !ordinary && !r->counted)
    {
        r->counted = true;
        if (!clustered(r))
            atomic_inc(&sparse_skips);
        else if (r->penalty && time_before(jiffies, r->resume_at))
            atomic_inc(&backoff_skips);
    }
    if (hol)
    {
        // A new isolated hole needs a full flight before making a copy.
        u32 wait = shared || (!clustered(r) && r->native_count == 2) ? rtt : rtt / 2;
        u64 now = div_u64(ktime_get_ns(), NSEC_PER_USEC);

        if (!ordinary && !urgent)
        {
            if (time_before(jiffies, r->next_emergency))
                return postpone(r, D_spacing_wait);
            if (!r->blocked && !r->stalled && r->native_count < 3)
                return postpone(r, D_history_wait);
            return postpone(r, D_age_wait);
        }
        if (now < r->sent_us + max_t(u32, 20000, wait))
            return postpone(r, D_delay_wait);
        r->due = jiffies;
    }
    if (!hol && (!timeout || !r->stalled))
        return postpone(r, D_ack_wait);
    // A response to an empty query can be checked on the next tick;
    // the long inter-probe interval applies only while still silent.
    if (time_before(jiffies, r->due) &&
        !(timeout && r->waiting && tp->segs_in != r->segs_in &&
          (!r->confirmed_once || time_after_eq(jiffies, r->confirm_after))))
        return postpone(r, D_delay_wait);

    if (native_pending(sk))
    {
        if (!r->yielded)
            atomic_inc(&rack_skips);
        r->yielded = true;
        return postpone(r, inet_csk(sk)->icsk_pending == ICSK_TIME_REO_TIMEOUT ? D_reo_wait : D_tlp_wait);
    }

    head = tcp_rtx_queue_head(sk);
    if (!head)
        return discard_copy(r, D_no_head);
    if (TCP_SKB_CB(head)->seq != r->seq)
        return discard_copy(r, D_different_head);
    if (TCP_SKB_CB(head)->sacked & TCPCB_SACKED_ACKED)
        return discard_copy(r, D_sacked);
    if (tcp_skb_timestamp_us(head) > r->sent_us)
        return discard_copy(r, D_newer_retry);
    if (!tp->snd_wnd)
        return discard_copy(r, D_zero_window);
    if (tp->rcv_nxt != ntohl(tcp_hdr(skb)->ack_seq))
        return discard_copy(r, D_peer_data);
    if (!skb_dst(skb) || skb_dst(skb) != __sk_dst_get(sk))
        return discard_copy(r, D_route_change);
    if (READ_ONCE(skb_dst(skb)->obsolete) > 0)
        return discard_copy(r, D_route_stale);

    // An empty ACK query does not replay payload. Keep it available
    // when Linux clears the retransmit flag or the data budget is empty.
    if (timeout && (!r->waiting || tp->segs_in == r->segs_in))
    {
        enum decision result;
        u32 delay;

        // Reserve the last 16 queries for long backoffs. At 200 ms RTT
        // a constant interval would exhaust the budget before an 8 s cut ends.
        if (r->probes < 4)
            delay = max_t(u32, 100000, rtt / 2);
        else if (r->probes < 8)
            delay = max_t(u32, 200000, rtt);
        else
            delay = max_t(u32, 850000, 3 * rtt);

        if (r->probes >= 24)
            return discard_copy(r, D_probe_limit);
        r->segs_in = tp->segs_in;
        r->probes++;
        r->due = jiffies + usecs_to_jiffies(delay);
        result = ask_peer(r, ca);
        if (result != D_probe_sent)
            return discard_copy(r, result);
        record_decision(r, result);
        r->waiting = true;
        return;
    }
    if (!(TCP_SKB_CB(head)->sacked & TCPCB_SACKED_RETRANS))
        return discard_copy(r, D_not_retrans);
    if (r->attempts >= 3)
        return discard_copy(r, D_hole_budget);
    if (!r->attempts && tp->bytes_acked - r->acked < (u64)(skb->len - skb_transport_offset(skb) -
                                                           tcp_hdr(skb)->doff * 4) *
                                                         32)
        return discard_copy(r, D_byte_budget);
    if (hol && r->attempts)
    {
        atomic_inc(&head_deferred);
        return discard_copy(r, D_repeated_copy);
    }
    if (tp->rack.mstamp >= r->sent_us || tp->rack.dsack_seen || tp->dsack_dups != r->dsack ||
        (hol && tp->rack.reo_wnd_steps > 1))
    {
        if (!r->yielded)
            atomic_inc(&rack_skips);
        if (tp->rack.mstamp >= r->sent_us)
            return discard_copy(r, D_rack_newer);
        if (tp->rack.dsack_seen)
            return discard_copy(r, D_dsack_live);
        if (tp->dsack_dups != r->dsack)
            return discard_copy(r, D_dsack_changed);
        return discard_copy(r, D_rack_window);
    }
    if (time_before(jiffies, r->cooldown))
        return discard_copy(r, D_cooldown);
    if (congested(tp))
        return discard_copy(r, D_queue_delay);
    if (tp->rack.reo_wnd_steps > 1)
    {
        // Only relax the RTO count for a stable historical window on a lone flow.
        if (!confirm_rto || !timeout || r->attempts || !r->waiting ||
            tp->rack.reo_wnd_steps > r->initial_reo ||
            inet_csk(sk)->icsk_retransmits < (shared ? 3 : 2) ||
            (!r->confirmed_once && r->probes >= 24))
            return discard_copy(r, D_confirm_required);
        if (!r->confirmed_once)
        {
            enum decision result;

            r->segs_in = tp->segs_in;
            r->probes++;
            r->due = jiffies + usecs_to_jiffies(max_t(u32, 100000, rtt + rtt / 8));
            result = ask_peer(r, ca);
            if (result != D_probe_sent)
                return discard_copy(r, result);
            record_decision(r, result);
            r->confirm_after = jiffies + usecs_to_jiffies(rtt);
            r->confirmed_once = true;
            return;
        }
    }
    // Never advance RACK, reset RTO or modify the retransmission tree.
    // Only a fresh kernel retry can supply another candidate.
    r->copy = NULL;
    r->attempts++;
    r->acked = tp->bytes_acked;
    skb_set_owner_w(skb, sk);
    ca->replaying = 1;
    status = ip_local_out(sock_net(sk), sk, skb);
    if (net_xmit_eval(status) == 0)
    {
        record_decision(r, D_sent);
        atomic_inc(&copies);
        if (hol)
        {
            if (urgent)
                atomic_inc(&emergencies);
            r->next_emergency = jiffies + usecs_to_jiffies((shared ? 32 : 8) * rtt);
            r->next_head = jiffies + usecs_to_jiffies((shared ? 64 : 24) * rtt);
            r->feedback = true;
            r->penalized = false;
            r->early_until = jiffies + usecs_to_jiffies(rtt * 3 / 4);
            r->retried = false;
            r->feedback_seq = r->seq;
            r->feedback_dsack = tp->dsack_dups;
            r->feedback_until = jiffies + usecs_to_jiffies(2 * rtt);
            atomic_inc(&head_copies);
        }
        if (timeout)
            atomic_inc(&rescues);
    }
    else
        record_decision(r, D_copy_output);
    ca->replaying = 0;
}

static void scan(struct work_struct *work)
{
    LIST_HEAD(batch);
    LIST_HEAD(keep);
    struct repair *r, *tmp;

    spin_lock_bh(&watch_lock);
    list_splice_init(&watches, &batch);
    spin_unlock_bh(&watch_lock);
    list_for_each_entry_safe(r, tmp, &batch, node)
    {
        struct sock *sk = r->sk;
        struct brutal *ca = inet_csk_ca(sk);

        list_del(&r->node);
        lock_sock(sk);
        if (inet_csk(sk)->icsk_ca_ops == &tcp_brutal_ops && ca->watch == r)
        {
            if (sk->sk_state == TCP_ESTABLISHED && tcp_sk(sk)->packets_out &&
                (r->copy || r->feedback || r->penalty || time_before(jiffies, r->idle)))
            {
                mutex_lock(&inspect_lock);
                if (READ_ONCE(repair_active))
                    inspect(r, ca, tcp_sk(sk));
                mutex_unlock(&inspect_lock);
                list_add_tail(&r->node, &keep);
                release_sock(sk);
                continue;
            }
            ca->watch = NULL;
        }
        if (r->copy)
            discard_copy(r, D_closed);
        release_sock(sk);
        sock_put(sk);
        kfree(r);
        atomic_dec(&pending);
    }
    spin_lock_bh(&watch_lock);
    list_splice_tail(&keep, &watches);
    if (READ_ONCE(repair_active) && !list_empty(&watches))
        schedule_delayed_work(&watchdog, msecs_to_jiffies(20));
    spin_unlock_bh(&watch_lock);
}

static struct repair *track(struct sock *sk, struct brutal *ca, struct tcp_sock *tp)
{
    struct repair *r;

    if (atomic_inc_return(&pending) > 4096)
        goto skip;
    r = kzalloc(sizeof(*r), GFP_ATOMIC);
    if (!r || !refcount_inc_not_zero(&sk->sk_refcnt))
    {
        kfree(r);
        goto skip;
    }
    r->sk = sk;
    r->una = tp->snd_una;
    r->delivered = tp->delivered;
    r->last_dsack = tp->dsack_dups;
    r->sacked = tp->sacked_out;
    r->una_at = r->sack_at = r->next_head = r->next_emergency = jiffies;
    r->progress = r->cooldown = jiffies;
    ca->watch = r;
    spin_lock_bh(&watch_lock);
    list_add_tail(&r->node, &watches);
    schedule_delayed_work(&watchdog, msecs_to_jiffies(20));
    spin_unlock_bh(&watch_lock);
    return r;
skip:
    atomic_inc(&watch_skips);
    atomic_dec(&pending);
    return NULL;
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
    if (!READ_ONCE(repair_active) || !sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
        sk->sk_family != AF_INET || sk->sk_state != TCP_ESTABLISHED ||
        inet_csk(sk)->icsk_ca_ops != &tcp_brutal_ops ||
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
    if (!READ_ONCE(redundancy) && (!inet_csk(sk)->icsk_retransmits || tp->rack.reo_wnd_steps <= 1))
        return NF_ACCEPT;
    if (ca->replaying || !len)
        return NF_ACCEPT;
    // Allocate a watcher only on a native head retry, never on fresh data.
    if (seq != tp->snd_una || !before(seq, tp->snd_nxt) || after(seq + len, tp->snd_nxt))
        return NF_ACCEPT;
    r = ca->watch;
    if (!r)
        r = track(sk, ca, tp);
    if (!r)
        return NF_ACCEPT;
    // Retire idle watches after the retry history expires.
    r->idle = jiffies + usecs_to_jiffies(8 * clamp_t(u32, tp->srtt_us >> 3, 20000, 500000));
    if (r->copy)
    {
        atomic_inc(&head_replaced);
        discard_copy(r, D_replaced);
    }
    r->candidate = atomic_inc_return(&head_retries);
    r->held = 0;
    note_native(r, seq, clamp_t(u32, tp->srtt_us >> 3, 20000, 500000));
    r->audited = r->native_count >= 2 || inet_csk(sk)->icsk_retransmits ||
                 inet_csk(sk)->icsk_ca_state == TCP_CA_Loss;
    if (r->feedback && r->feedback_seq == seq)
        r->retried = true;
    if (!tp->snd_wnd)
        return decline(r, D_zero_window);
    if (skb_is_gso(skb))
        return decline(r, D_aggregate);
    if (len > tp->mss_cache)
        return decline(r, D_oversize);
    if (!tp->srtt_us)
        return decline(r, D_no_rtt);
    if ((tp->srtt_us >> 3) > 500000)
        return decline(r, D_high_rtt);
    if (!inet_csk(sk)->icsk_retransmits && inet_csk(sk)->icsk_ca_state != TCP_CA_Loss)
    {
        bool shared = ca->group && READ_ONCE(ca->group->members) > 1;

        if (r->native_count < 2)
            return decline(r, D_first_retry);
        if (shared && r->native_count < 3)
            return decline(r, D_shared_depth);
        if (!severe_history(r, shared))
        {
            atomic_inc(&sparse_skips);
            return decline(r, D_sparse_history);
        }
        if (tp->sacked_out < 32)
            return decline(r, D_little_sack);
        if (tp->snd_nxt - seq < tp->snd_wnd / 4)
            return decline(r, D_little_flight);
        if (!tp->lost_out)
            return decline(r, D_no_loss);
        if (congested(tp))
            return decline(r, D_queue_delay);
        if (tp->rack.dsack_seen)
            return decline(r, D_dsack_live);
        if (tp->rack.reo_wnd_steps > 1)
            return decline(r, D_rack_window);
        if (time_before(jiffies, r->cooldown))
            return decline(r, D_cooldown);
    }
    // Avoid copying candidates that cannot pass the per-hole budget.
    if (r->una == seq && r->attempts >= 3)
        return decline(r, D_hole_budget);
    if (r->una == seq && r->attempts && !inet_csk(sk)->icsk_retransmits &&
        inet_csk(sk)->icsk_ca_state != TCP_CA_Loss)
        return decline(r, D_repeated_copy);
    skb_dst_force(skb);
    if (!skb_dst(skb))
        return decline(r, D_no_route);
    r->copy = skb_copy(skb, GFP_ATOMIC);
    if (!r->copy)
        return decline(r, D_allocation);

    {
        u32 rtt = max_t(u32, tp->srtt_us >> 3, 20000);
        u32 delay = rtt + rtt / 8;

        // Shorten only a known SACK-active hole's initial wait. The
        // scanner still checks elapsed time, current head and RACK.
        if (brutal_head_blocked(ca, tp) && !inet_csk(sk)->icsk_retransmits &&
            inet_csk(sk)->icsk_ca_state != TCP_CA_Loss)
            delay = rtt + max_t(u32, 5000, rtt / 12);
        r->confirmed_once = false;
        r->waiting = false;
        r->counted = false;
        r->yielded = false;
        r->seq = seq;
        r->initial_reo = tp->rack.reo_wnd_steps;
        r->dsack = tp->dsack_dups;
        r->sent_us = max_t(u64, tp->tcp_mstamp, tcp_skb_timestamp_us(skb));
        r->due = jiffies + usecs_to_jiffies(delay);
        r->expiry = r->due + (inet_csk(sk)->icsk_ca_state == TCP_CA_Loss ||
                                      inet_csk(sk)->icsk_retransmits
                                  ? 6 * HZ
                                  : usecs_to_jiffies(max_t(u32, 80000, rtt)));
        atomic_inc(&candidates);
    }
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

static int start_repair(void)
{
    return register_pernet_subsys(&repair_net);
}

void brutal_repair_exit(void)
{
    struct repair *r, *tmp;

    if (!repair_active)
        return;
    WRITE_ONCE(repair_active, false);
    unregister_pernet_subsys(&repair_net);
    synchronize_net();
    cancel_delayed_work_sync(&watchdog);
    list_for_each_entry_safe(r, tmp, &watches, node)
    {
        struct sock *sk = r->sk;
        struct brutal *ca = inet_csk_ca(sk);

        list_del(&r->node);
        lock_sock(sk);
        if (inet_csk(sk)->icsk_ca_ops == &tcp_brutal_ops && ca->watch == r)
            ca->watch = NULL;
        if (r->copy)
            discard_copy(r, D_closed);
        release_sock(sk);
        sock_put(sk);
        atomic_dec(&pending);
        kfree(r);
    }
}
#else
bool brutal_head_blocked(const struct brutal *ca, const struct tcp_sock *tp)
{
    return false;
}

static int start_repair(void)
{
    return -EOPNOTSUPP;
}
void brutal_repair_exit(void)
{
}
#endif

// Sysfs serializes parameter access. A single write avoids intermediate
// dependency states and lets hook registration fail before committing.
static int features_get(char *buf, const struct kernel_param *kp)
{
    return scnprintf(buf, PAGE_SIZE, "%u\n", (unsigned int)window_guard | ((unsigned int)redundancy << 1) | ((unsigned int)confirm_rto << 2));
}

static int features_set(const char *val, const struct kernel_param *kp)
{
    unsigned int mask;
    int err = 0;

    if (kstrtouint(val, 10, &mask) || mask > 7)
        return -EINVAL;
    // The legacy bool parameters handle module loading, including older DKMS versions.
    if (READ_ONCE(THIS_MODULE->state) != MODULE_STATE_LIVE || !try_module_get(THIS_MODULE))
        return -EBUSY;
    if ((mask & 6) && !repair_active)
    {
        err = start_repair();
        if (err)
            goto out;
    }
    if (!(mask & 6) && repair_active)
        brutal_repair_exit();
    mutex_lock(&inspect_lock);
    confirm_rto = !!(mask & 4);
    WRITE_ONCE(redundancy, !!(mask & 2));
    WRITE_ONCE(repair_active, !!(mask & 6));
    WRITE_ONCE(window_guard, !!(mask & 1));
    mutex_unlock(&inspect_lock);
out:
    module_put(THIS_MODULE);
    return err;
}

static const struct kernel_param_ops features_ops = {.set = features_set, .get = features_get};
module_param_cb(features, &features_ops, NULL, 0644);
MODULE_PARM_DESC(features, "Runtime only: window=1, redundancy=2, confirm=4");

int brutal_repair_init(void)
{
    repair_active = redundancy || confirm_rto;
    return repair_active ? start_repair() : 0;
}
