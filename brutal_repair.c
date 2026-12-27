// SPDX-License-Identifier: GPL-2.0
// Optional IPv4 repair of retransmissions. Never retain a pointer into
// TCP's retransmit queue. The copy owns all packet data and a route ref.
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/netfilter_ipv4.h>
#include <linux/workqueue.h>
#include <net/ip.h>
#include "brutal.h"

static bool confirm_rto;
module_param(confirm_rto, bool, 0444);
MODULE_PARM_DESC(confirm_rto, "Allow one twice-confirmed rescue after repeated RTO despite historical reordering");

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
    unsigned long progress, due, expiry, cooldown;
    u32 segs_in;
    u8 attempts, probes;
    bool waiting, confirmed_once;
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

// During RTO backoff the payload may already have arrived. Ask for a
// current cumulative ACK first, using TCP keepalive sequence semantics.
// Never truncate an authenticated TCP option or a segment carrying SACK.
static bool ask_peer(struct repair *r, struct brutal *ca)
{
    struct sock *sk = r->sk;
    struct sk_buff *skb = skb_copy(r->copy, GFP_ATOMIC);
    struct tcphdr *th;
    struct iphdr *iph;
    unsigned int len;
    int status;

    if (!skb)
        return false;
    th = tcp_hdr(skb);
    len = th->doff * 4;
    if (len != sizeof(*th) &&
        (len != sizeof(*th) + TCPOLEN_TSTAMP_ALIGNED ||
         ntohl(((const __be32 *)(th + 1))[0]) != 0x0101080a))
    {
        kfree_skb(skb);
        return false;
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
        return false;
    atomic_inc(&probes);
    return true;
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
    if (r->seq != tp->snd_una || time_after(jiffies, r->expiry))
        goto discard;
    hol = !timeout && repeat_ready(r, tp, shared);
    ordinary = hol && clustered(r) && repair_head(r, tp, rtt) &&
               (!r->penalty || time_after_eq(jiffies, r->resume_at)) && time_after_eq(jiffies, r->next_head);
    // A stationary, SACK-backed head can exhaust the receive window.
    // Allow one late fallback even with sparse history or ordinary backoff.
    // Never bypass current RACK/DSACK evidence or the per-hole byte budget.
    urgent = hol && !ordinary && (r->blocked || r->stalled || r->native_count >= 3) &&
             time_after_eq(jiffies, r->una_at + usecs_to_jiffies(shared ? 2 * rtt : 3 * rtt / 2)) &&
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
        u32 wait = ordinary ? rtt / 2 : 3 * rtt / 4;
        u64 now = div_u64(ktime_get_ns(), NSEC_PER_USEC);

        if ((!ordinary && !urgent) || now < r->sent_us + max_t(u32, 20000, wait))
            return;
        r->due = jiffies;
    }
    if ((!hol && (!timeout || !r->stalled)) || time_before(jiffies, r->due))
        return;

    // A pending timer can protect another hole. Keep the candidate
    // until expiry but never emit a packet while Linux owns the decision.
    // Revalidate queue, timestamps, RACK and DSACK on the next scan.
    if (native_pending(sk))
    {
        if (!r->yielded)
            atomic_inc(&rack_skips);
        r->yielded = true;
        return;
    }

    head = tcp_rtx_queue_head(sk);
    if (!head || TCP_SKB_CB(head)->seq != r->seq ||
        (TCP_SKB_CB(head)->sacked & TCPCB_SACKED_ACKED) ||
        !(TCP_SKB_CB(head)->sacked & TCPCB_SACKED_RETRANS) ||
        tcp_skb_timestamp_us(head) > r->sent_us || !tp->snd_wnd ||
        tp->rcv_nxt != ntohl(tcp_hdr(skb)->ack_seq) ||
        !skb_dst(skb) || skb_dst(skb) != __sk_dst_get(sk) || READ_ONCE(skb_dst(skb)->obsolete) > 0)
        goto discard;
    if (!timeout && (!tp->sacked_out || tp->snd_nxt - tp->snd_una < tp->snd_wnd / (hol ? 4 : 2)))
        goto discard;

    // A single data copy at most per SACK-active hole. Do not race
    // RACK when it has already seen a later transmission.
    if (hol && r->attempts)
    {
        atomic_inc(&head_deferred);
        goto discard;
    }
    if (hol && (tp->rack.mstamp >= r->sent_us || tp->rack.reo_wnd_steps > 1 ||
                tp->rack.dsack_seen || tp->dsack_dups != r->dsack))
    {
        if (!r->yielded)
            atomic_inc(&rack_skips);
        goto discard;
    }

    // Distinguish silence from a peer that still reports the same gap.
    // Leave the native RTO schedule intact even if the reverse path is down.
    if (timeout && (!r->waiting || tp->segs_in == r->segs_in))
    {
        if (r->probes >= 24)
            goto discard;
        r->segs_in = tp->segs_in;
        r->probes++;
        r->due = jiffies + usecs_to_jiffies(max_t(u32, 100000, rtt + rtt / 8));
        r->waiting = ask_peer(r, ca);
        return;
    }
    // Any new DSACK, delivery evidence or congestion still cancels rescue.
    if (tp->rack.mstamp >= r->sent_us || tp->rack.dsack_seen ||
        tp->dsack_dups != r->dsack || time_before(jiffies, r->cooldown) || congested(tp))
        goto discard;
    // Only relax the historical reordering multiplier on explicit opt-in.
    // Observe two separate inbound intervals without cumulative or SACK
    // progress, with a fresh empty probe between them. This does not
    // establish that the incoming packets were responses to our probes.
    if (tp->rack.reo_wnd_steps > 1)
    {
        if (!confirm_rto || inet_csk(sk)->icsk_retransmits < 3 || r->attempts ||
            !r->waiting || r->probes >= 24)
            goto discard;
        if (!r->confirmed_once)
        {
            r->segs_in = tp->segs_in;
            r->probes++;
            r->due = jiffies + usecs_to_jiffies(max_t(u32, 100000, rtt + rtt / 8));
            if (!ask_peer(r, ca))
                goto discard;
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
    ca->replaying = 0;
    return;
discard:
    kfree_skb(skb);
    r->copy = NULL;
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
            if (sk->sk_state == TCP_ESTABLISHED && tcp_sk(sk)->packets_out)
            {
                inspect(r, ca, tcp_sk(sk));
                list_add_tail(&r->node, &keep);
                release_sock(sk);
                continue;
            }
            ca->watch = NULL;
        }
        release_sock(sk);
        kfree_skb(r->copy);
        sock_put(sk);
        kfree(r);
        atomic_dec(&pending);
    }
    spin_lock_bh(&watch_lock);
    list_splice_tail(&keep, &watches);
    if (!list_empty(&watches))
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
    if (!sk || sk != skb->sk || !sk_fullsock(sk) || sk->sk_protocol != IPPROTO_TCP ||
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
    if (ca->replaying || !tp->snd_wnd || !len)
        return NF_ACCEPT;
    r = ca->watch;
    if (!r)
        r = track(sk, ca, tp);
    if (!r || seq != tp->snd_una || !before(seq, tp->snd_nxt) || after(seq + len, tp->snd_nxt))
        return NF_ACCEPT;
    atomic_inc(&head_retries);
    note_native(r, seq, clamp_t(u32, tp->srtt_us >> 3, 20000, 500000));
    if (r->feedback && r->feedback_seq == seq)
        r->retried = true;
    // A newer native transmission always supersedes the retained packet,
    // even when it fails the admission checks below.
    if (r->copy)
    {
        atomic_inc(&head_replaced);
        kfree_skb(r->copy);
        r->copy = NULL;
    }
    if (skb_is_gso(skb) || len > tp->mss_cache || !tp->srtt_us || (tp->srtt_us >> 3) > 500000)
        return NF_ACCEPT;
    if (r->una == seq && r->attempts >= 3)
        return NF_ACCEPT;
    if (tp->bytes_acked - r->acked < (u64)len * 32 && !(r->attempts && r->una == seq))
        return NF_ACCEPT;
    // Retain eligible retries until the scanner can distinguish urgent
    // recovery from ordinary speculation. Neither decision is final here.
    if (!inet_csk(sk)->icsk_retransmits && inet_csk(sk)->icsk_ca_state != TCP_CA_Loss &&
        (!repeat_ready(r, tp, ca->group && READ_ONCE(ca->group->members) > 1) ||
         congested(tp) || tp->rack.dsack_seen || tp->rack.reo_wnd_steps > 1 || time_before(jiffies, r->cooldown) ||
         !tp->sacked_out || !tp->lost_out || tp->snd_nxt - seq < tp->snd_wnd / 4))
        return NF_ACCEPT;

    skb_dst_force(skb);
    r->copy = skb_dst(skb) ? skb_copy(skb, GFP_ATOMIC) : NULL;
    if (r->copy)
    {
        u32 rtt = max_t(u32, tp->srtt_us >> 3, 20000);
        u32 delay = rtt + (r->stalled ? rtt / 8 : rtt / 3);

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

int brutal_repair_init(void)
{
    return redundancy ? register_pernet_subsys(&repair_net) : 0;
}

void brutal_repair_exit(void)
{
    struct repair *r, *tmp;

    if (!redundancy)
        return;
    unregister_pernet_subsys(&repair_net);
    synchronize_net();
    cancel_delayed_work_sync(&watchdog);
    list_for_each_entry_safe(r, tmp, &watches, node)
    {
        list_del(&r->node);
        kfree_skb(r->copy);
        sock_put(r->sk);
        kfree(r);
    }
}
#else
bool brutal_head_blocked(const struct brutal *ca, const struct tcp_sock *tp)
{
    return false;
}

int brutal_repair_init(void)
{
    return redundancy ? -EOPNOTSUPP : 0;
}
void brutal_repair_exit(void)
{
}
#endif
