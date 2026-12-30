// The congestion control: rate and cwnd, loss compensation, and the group clock
#include <linux/module.h>
#include <linux/math64.h>
#include "brutal.h"

static bool sack_recovery = true;
module_param(sack_recovery, bool, 0644);
MODULE_PARM_DESC(sack_recovery, "Bound SACK head retransmission backoff including extended recovery");

// Allow old modprobe.d settings without running any repair machinery.
static bool legacy_redundancy, legacy_confirm, legacy_audit;
module_param_named(redundancy, legacy_redundancy, bool, 0);
module_param_named(confirm_rto, legacy_confirm, bool, 0);
module_param_named(audit, legacy_audit, bool, 0);

static bool window_guard;
module_param(window_guard, bool, 0644);
MODULE_PARM_DESC(window_guard, "Adaptive receive-window pacing for single-flow loss recovery (experimental)");

#define MIN_PKT_INFO_SAMPLES 50
#define ACK_SCALE 1000U
#define MIN_ACK_RATE 800U
#define EPOCH_US (USEC_PER_SEC / 4)

// An unused reserved slot is returned to the group this long after its time
#define RESV_STALE_NS (20 * NSEC_PER_MSEC)
// Max lag of the group clock behind real time (token bucket depth)
#define GROUP_MAX_LAG_NS (1 * NSEC_PER_MSEC)

// Configured rate compensated for this socket's loss
static u64 brutal_effective_rate(const struct brutal *brutal)
{
    u64 rate = brutal->group ? READ_ONCE(brutal->group->rate) : brutal->rate;

    // A node budget is shared by data and retransmits. Keep framing
    // headroom and drain queues without double-counting lost packets.
    if (!brutal->pressure && brutal->ack_rate < ACK_SCALE)
        return div_u64(rate * (960 + min_t(u32, ACK_SCALE - brutal->ack_rate, 20)), ACK_SCALE);
    return div_u64(rate * (96 - brutal->pressure), 100);
}

static void advance_slots(struct brutal *brutal, u32 epoch)
{
    // Keep v2's four buckets. Clear skipped epochs even after an idle period.
    for (u32 i = 0; i < min_t(u32, epoch - brutal->epoch, PKT_INFO_SLOTS); i++)
        brutal->slots[(epoch - i) % PKT_INFO_SLOTS] = (struct brutal_pkt_info){0};
    brutal->epoch = epoch;
}

// Scale the recovery reserve with the actual sequence space occupied.
// No timer or extra per-socket allocation. A fresh ACK releases the
// additional reserve for an aging hole on the next rate update.
static u64 brutal_guard_rate(u64 rate, u64 bdp, u32 base, u32 loss, u32 wnd, u32 mss,
                             u32 used, u32 sacked, u32 age)
{
    u32 extra, horizon;
    u64 ceiling;

    if (base < 40000 || !loss || !sacked || !mss || wnd < 64ULL * mss ||
        wnd >= 2 * bdp || used < wnd / 4)
        return rate;

    // Sustained high loss or a burst needs room to drain retransmissions.
    // Gradually unwind the restraint between 6 and 9 percent loss.
    if (loss >= 90)
        return rate;
    extra = base / 4;
    if (used >= wnd / 2)
        extra += base / 4;
    if (age >= base / 2 && (u64)sacked * mss >= wnd / 4)
        extra += base / 4;
    if (loss > 60)
        extra = div_u64((u64)extra * (90 - loss), 30);

    // For a small window keep at least a quarter of the current rate.
    // The blend returns to the unguarded rate without a step at 9%.
    horizon = base + extra;
    ceiling = div_u64((u64)wnd * USEC_PER_SEC, horizon);
    ceiling = min(rate, max(rate / 4, ceiling));
    if (loss > 60)
        ceiling += div_u64((rate - ceiling) * (loss - 60), 30);
    return ceiling;
}

// Estimate a wire budget from aggregate ACK/SACK progress, not the sum
// of per-socket peak rates. A busy flow votes once per measurement window.
// Expiring those votes lets a single download reclaim idle connections' shares.
static u64 brutal_peer_rate(struct sock *sk, const struct rate_sample *rs)
{
    struct brutal *ca = inet_csk_ca(sk);
    struct brutal_peer *p = ca->peer;
    struct tcp_sock *tp = tcp_sk(sk);
    u64 now, ceiling, elapsed, share = U64_MAX;
    u32 period, active;

    if (!p || READ_ONCE(p->members) < 2)
        return share;
    now = tp->tcp_mstamp;
    period = clamp_t(u32, tp->srtt_us >> 2, 100000, 600000);
    ceiling = READ_ONCE(ca->group->rate);
    spin_lock_bh(&p->lock);
    elapsed = now > p->start_us ? now - p->start_us : 0;
    if (!p->start_us || elapsed > 4ULL * period || p->ceiling != ceiling)
    {
        p->ceiling = ceiling;
        p->budget = max_t(u64, MIN_PACING_RATE, ceiling / 4);
        p->probing = true;
        p->previous = 0;
        p->active = 0;
        p->delivered = p->lost = 0;
        p->start_us = now;
        p->generation++;
    }
    else if (elapsed >= period)
    {
        if (p->active > 1 && p->delivered)
        {
            u64 delivered = div64_u64(p->delivered * USEC_PER_SEC, elapsed);
            u64 target = p->budget;

            // A single burst need not mean saturation. Keep probing unless
            // loss is well above ordinary path noise. Scale the previous
            // pacing request by the surviving fraction: observed delivery
            // alone understates the request needed on timer-limited hosts.
            // The first window includes unscheduled initial flights, so
            // wait for a window with an actual shared pacing request.
            if (p->previous > 1 && p->lost * 10 > p->delivered && p->delivered >= 64 * 1024)
            {
                u64 drop = div64_u64(p->lost * 1000, p->lost + p->delivered);

                target -= div_u64(target * min_t(u64, 400, drop), 1000);
                p->probing = false;
            }
            else if (delivered >= target / 3 && p->lost * 10 <= p->delivered)
                target += target / (p->probing ? 4 : 24);
            p->budget = clamp_t(u64, target, MIN_PACING_RATE, ceiling);
        }
        p->previous = p->active;
        p->active = 0;
        p->delivered = p->lost = 0;
        p->start_us = now;
        p->generation++;
    }
    if (rs)
    {
        p->delivered += (u64)rs->acked_sacked * tp->mss_cache;
        p->lost += (u64)rs->losses * tp->mss_cache;
        if (ca->peer_generation != p->generation && rs->acked_sacked &&
            (tp->write_seq != tp->snd_nxt || tp->packets_out >= MIN_CWND))
        {
            ca->peer_generation = p->generation;
            p->active++;
        }
    }
    active = min(READ_ONCE(p->members), max(p->previous, p->active));
    if (active > 1)
        share = max_t(u64, 1, div_u64(p->budget, active));
    spin_unlock_bh(&p->lock);
    return share;
}

static void brutal_update_sample(struct sock *sk, const struct rate_sample *rs)
{
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *brutal = inet_csk_ca(sk);

    u32 base = tcp_min_rtt(tp), rtt = max_t(u32, tp->srtt_us >> 3, 1000);
    u32 epoch = div_u64(tp->tcp_mstamp, EPOCH_US);
    u32 acked = 0, losses = 0, recent = 0, recent_loss = 0;
    u32 loss = 0;
    u64 rate, bdp, cwnd, share;
    u32 cwnd_gain;

    advance_slots(brutal, epoch);
    for (int i = 0; i < PKT_INFO_SLOTS; i++)
    {
        const struct brutal_pkt_info *slot = &brutal->slots[i];
        u32 age = (epoch - i) % PKT_INFO_SLOTS;

        acked += slot->acked;
        losses += slot->losses;
        if (age < 2)
        {
            recent += slot->acked + slot->losses;
            recent_loss += slot->losses;
        }
    }
    if (acked + losses >= MIN_PKT_INFO_SAMPLES)
    {
        loss = div_u64((u64)losses * ACK_SCALE, acked + losses);
        if (recent >= 32)
        {
            u32 fast = div_u64((u64)recent_loss * ACK_SCALE, recent);

            // Respond to bursts quickly without exceeding the v2 1.25x ceiling.
            if (fast > loss)
                loss = (loss + 3 * fast) / 4;
        }
    }
    // Do not treat a late ACK as extra available bandwidth. Scale the
    // queue response by baseline RTT and cap it for route changes.
    if (base == ~0U || !base)
        base = rtt;
    if (rtt > base + max_t(u32, 3000, base / 32))
        brutal->pressure = min_t(u64, 25, div_u64((u64)(rtt - base) * 72, rtt));
    else
        brutal->pressure = 0;

    // Under light loss, reclaim at most two percentage points of headroom.
    brutal->ack_rate = ACK_SCALE - min(loss, ACK_SCALE - MIN_ACK_RATE);
    share = brutal_peer_rate(sk, rs);
    rate = min(brutal_effective_rate(brutal), share);
    cwnd_gain = brutal->group ? READ_ONCE(brutal->group->cwnd_gain) : brutal->cwnd_gain;

    // Packets in flight over one RTT at this rate, times the gain. Done in u64
    // with a microsecond RTT (floored at 1 ms) so short RTTs keep precision
    bdp = mul_u64_u64_div_u64(rate, max_t(u32, base, USEC_PER_MSEC), USEC_PER_SEC);
    cwnd = div_u64(bdp * cwnd_gain, 10 * tp->mss_cache);

    // Keep recovery moving when several adjacent segments were lost.
    // No increase to the shared wire rate. Respect the configured gain.
    if (!brutal->pressure && loss)
    {
        // v1 loss-proportional recovery room, bounded to 10%. Do not
        // grant it when the peer's window is already the tighter limit.
        u64 extra = min_t(u64, cwnd / 4, brutal->burst);

        if ((u64)tp->snd_wnd > bdp && rtt <= base + base / 32)
            extra = max(extra, div_u64(cwnd * min(loss, 50U), 500));
        cwnd += extra;
    }

    // The node clock remains the outer budget across all peers.
    tp->snd_cwnd = clamp_t(u64, cwnd, MIN_CWND, min_t(u32, tp->snd_cwnd_clamp, INT_MAX));

    // Socket pacing and the group clock otherwise both wait for the
    // previous burst. Allow a grouped sender to catch up after a timer
    // wakeup, but only while RTT remains near the floor. Reservations
    // still use the original group budget, including retransmitted bytes.
    // A SACK gap alone cannot
    // distinguish a lost head from a slow receiver. Let the window
    // guard below act only when sequence space is actually scarce.
    if (brutal->group && !brutal->pressure)
        rate += rate / 2;
    // With a single sender, avoid spending catch-up credit on a train
    // of new data behind a persistent gap. A small SACK train alone
    // is normal. Under heavier loss start reserving space earlier.
    if (loss && base >= 40000 && tp->sacked_out >= 16 &&
        (u64)tp->sacked_out * tp->mss_cache >= tp->snd_wnd / (loss >= 30 ? 8 : 4) &&
        (u32)(tp->tcp_mstamp - brutal->progress_us) >= base / 4 &&
        tp->snd_wnd >= 64U * tp->mss_cache && tp->lost_out <= tp->retrans_out &&
        !inet_csk(sk)->icsk_retransmits && inet_csk(sk)->icsk_ca_state != TCP_CA_Loss &&
        (!brutal->group || READ_ONCE(brutal->group->members) == 1))
    {
        // Spread a full window over two RTTs, rising smoothly to three
        // between 3% and 5% loss. Keep the original recovery floor.
        u32 extra = min(loss, 50U) - min(loss, 30U);
        u32 horizon = rtt + div_u64((u64)rtt * extra, 40);
        u64 budget = div_u64((u64)tp->snd_wnd * (USEC_PER_SEC / 2), horizon);

        rate = min(rate, max(rate / 3, budget));
    }
    // Avoid alternating between catch-up bursts and window stalls on
    // long lossy paths. Keep a single sender close to its wire budget
    // while SACKs accumulate, even when cumulative ACKs briefly resume.
    // Do not slow pending native retransmissions or shared groups.
    if (loss >= 30 && base >= 80000 && tp->sacked_out >= 32 &&
        tp->lost_out <= tp->retrans_out && !inet_csk(sk)->icsk_retransmits &&
        inet_csk(sk)->icsk_ca_state != TCP_CA_Loss && brutal->group &&
        READ_ONCE(brutal->group->members) == 1 && !brutal->pressure)
    {
        u32 queued = tp->write_seq - tp->snd_nxt;

        rate = min(rate, brutal_effective_rate(brutal));
        // A draining write queue can leave a hole without later ACKs.
        // Stretch only the last small train, never a pending retransmit.
        // Keep a floor to avoid delaying a short response indefinitely.
        if (queued && queued <= 128U * 1024 && tp->snd_wnd >= 64U * tp->mss_cache &&
            (u32)(tp->tcp_mstamp - brutal->progress_us) >= base / 4)
        {
            u64 tail = div_u64((u64)queued * USEC_PER_SEC, rtt);

            rate = min(rate, max(rate / 8, tail));
        }
    }
    // Spread the last fraction of a closing window across the expected
    // feedback interval. Count all outstanding sequence space, including
    // bytes still in flight. Never throttle a pending kernel retransmit.
    if (tp->sacked_out && !brutal->pressure && !tp->lost_out &&
        tp->snd_wnd >= 64 * tp->mss_cache && base >= 40000)
    {
        u32 used = tp->snd_nxt - tp->snd_una;
        u32 age = (u32)(tp->tcp_mstamp - brutal->progress_us);

        if (used >= tp->snd_wnd - tp->snd_wnd / 4 && age >= rtt / 4 &&
            (u64)tp->sacked_out * tp->mss_cache >= tp->snd_wnd / 4)
        {
            u32 space = tp->snd_wnd - min(tp->snd_wnd, used);
            u32 horizon = max(rtt / 4, rtt - min(rtt, age));
            u64 drain = div_u64((u64)space * USEC_PER_SEC, horizon);

            // Keep ACK feedback flowing even when the window is nearly full.
            rate = min(rate, max(rate / 4, drain));
        }
    }
    // This is a new-data pacing hint. Yield to the kernel on a timeout,
    // pending retransmission, or a shared budget. Never alter RACK or RTO.
    if (READ_ONCE(window_guard) && !brutal->pressure && !inet_csk(sk)->icsk_retransmits &&
        inet_csk(sk)->icsk_ca_state != TCP_CA_Loss && tp->lost_out <= tp->retrans_out &&
        (!brutal->group || READ_ONCE(brutal->group->members) == 1))
        rate = brutal_guard_rate(rate, bdp, base, loss, tp->snd_wnd, tp->mss_cache,
                                 tp->snd_nxt - tp->snd_una, tp->sacked_out,
                                 (u32)(tp->tcp_mstamp - brutal->progress_us));
    rate = min(rate, share);
    WRITE_ONCE(sk->sk_pacing_rate, min_t(u64, rate, READ_ONCE(sk->sk_max_pacing_rate)));
}

void brutal_update_rate(struct sock *sk)
{
    brutal_update_sample(sk, NULL);
}

// Segments tcp_write_xmit puts in one skb at this rate (mirrors tcp_tso_autosize)
static u32 brutal_tso_segs_estimate(const struct sock *sk, u64 rate, u32 mss)
{
    unsigned long bytes = rate >> READ_ONCE(sk->sk_pacing_shift);

#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 18, 0)
    u32 r = tcp_min_rtt(tcp_sk(sk)) >> READ_ONCE(sock_net(sk)->ipv4.sysctl_tcp_tso_rtt_log);
    if (r < BITS_PER_TYPE(sk->sk_gso_max_size))
        bytes += sk->sk_gso_max_size >> r;
#endif
    bytes = min_t(unsigned long, bytes, sk->sk_gso_max_size);
    return clamp_t(u32, bytes / mss, 2, sk->sk_gso_max_segs);
}

// Bytes tcp_write_xmit is about to send in one go
static u32 brutal_burst_estimate(const struct sock *sk, u64 rate, u32 unsent)
{
    const struct tcp_sock *tp = tcp_sk(sk);
    u32 segs = brutal_tso_segs_estimate(sk, rate, tp->mss_cache);

    segs = min(segs, tp->snd_cwnd - tcp_packets_in_flight(tp));
    unsent = min(unsent, tcp_wnd_end(tp) - tp->snd_nxt);
    return min_t(u32, segs * tp->mss_cache, unsent);
}

// Called from the TSO hook, which the kernel invokes once at the start of every
// tcp_write_xmit / tcp_xmit_retransmit_queue, under the socket lock, before it
// checks pacing. This is where a group member claims its slot on the group clock.
static void brutal_group_reserve(struct sock *sk)
{
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *brutal = inet_csk_ca(sk);
    struct brutal_group *g = brutal->group;
    u64 now = tp->tcp_clock_cache;
    u64 rate, start, burst_rate;
    u32 unsent, burst;

    if (!g)
        return;

    rate = brutal_effective_rate(brutal);

    // Settle the previous reservation against what was actually sent
    if (brutal->resv_bytes)
    {
        u64 sent = tp->bytes_sent - brutal->resv_bytes_sent;
        s64 delta;

        if (!sent && (s64)(now - brutal->resv_start_ns) < (s64)RESV_STALE_NS)
        {
            // Pacing timer wake-up (or a blocked send): the slot is still ours
            if (tp->tcp_wstamp_ns < brutal->resv_start_ns)
                tp->tcp_wstamp_ns = brutal->resv_start_ns;
            return;
        }
        delta = (s64)sent - (s64)brutal->resv_bytes; // < 0: give time back
        spin_lock_bh(&g->lock);
        if (delta >= 0)
            g->next_ns += div64_u64((u64)delta * NSEC_PER_SEC, rate);
        else
            g->next_ns -= div64_u64((u64)(-delta) * NSEC_PER_SEC, rate);
        g->sent_bytes += sent;
        spin_unlock_bh(&g->lock);
        brutal->resv_bytes = 0;
    }

    // Reserve the next burst, if this call can actually send one
    unsent = tp->write_seq - tp->snd_nxt;
    if (!unsent)
    {
        if (tp->lost_out <= tp->retrans_out)
            return;
        unsent = tp->mss_cache; // retransmission pending
    }
    if (tcp_packets_in_flight(tp) >= tp->snd_cwnd || !after(tcp_wnd_end(tp), tp->snd_nxt))
        return;

    // A capped peer sends smaller bursts. Charge bytes at the node
    // rate, keeping v2.0.21 reservations intact for a single connection.
    burst_rate = rate;
    if (brutal->peer && READ_ONCE(brutal->peer->members) > 1)
        burst_rate = min_t(u64, rate, READ_ONCE(sk->sk_pacing_rate));
    burst = brutal_burst_estimate(sk, burst_rate, unsent);

    spin_lock_bh(&g->lock);
    // Do not spend accumulated idle credit on a queue that is already growing.
    start = max(g->next_ns, now - (brutal->pressure ? 0 : GROUP_MAX_LAG_NS));
    g->next_ns = start + div64_u64((u64)burst * NSEC_PER_SEC, rate);
    spin_unlock_bh(&g->lock);

    brutal->resv_start_ns = start;
    brutal->resv_bytes = burst;
    brutal->resv_bytes_sent = tp->bytes_sent;
    if (tp->tcp_wstamp_ns < start)
        tp->tcp_wstamp_ns = start;
}

#ifdef BRUTAL_HAVE_TSO_SEGS
// Linux 7.4+ and kernels with the BBRv3 patchset (XanMod, pf-kernel and others):
// tso_segs replaces tcp_tso_autosize, so the return value is the burst size, not a floor.
static u32 brutal_tso_segs(struct sock *sk, u32 mss_now)
{
    brutal_group_reserve(sk);
    return brutal_tso_segs_estimate(sk, READ_ONCE(sk->sk_pacing_rate), mss_now);
}
#else
static u32 brutal_min_tso_segs(struct sock *sk)
{
    brutal_group_reserve(sk);
    return 2;
}
#endif

static void brutal_init(struct sock *sk)
{
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *brutal = inet_csk_ca(sk);

    brutal_sockopt_install(sk);

    tp->snd_ssthresh = TCP_INFINITE_SSTHRESH;

    memset(brutal, 0, sizeof(*brutal));
    brutal->rate = INIT_PACING_RATE;
    brutal->cwnd_gain = INIT_CWND_GAIN;
    brutal->ack_rate = ACK_SCALE;

    brutal_apply_rule(sk, brutal);
    if (brutal->group)
        brutal_update_rate(sk);

    // Pacing is REQUIRED for Brutal to work
    cmpxchg(&sk->sk_pacing_status, SK_PACING_NONE, SK_PACING_NEEDED);
}

// A sub-MSS remainder can be held by Nagle until the missing ACK.
// Linux counts SACKed packets in packets_out, so its thin-stream path
// misses a drained response blocked on just a few sequence holes.
// On repeated RTO only, limit the input to Linux's *next* doubling.
// Never rearm timers, touch RACK, roll back counters or send data here.
static void brutal_sack_timeout(struct sock *sk)
{
    struct inet_connection_sock *icsk = inet_csk(sk);
    const struct tcp_sock *tp = tcp_sk(sk);
    const struct brutal *ca = inet_csk_ca(sk);
    u32 base, holes, quiet;
    bool recent;

    if (icsk->icsk_ca_state != TCP_CA_Loss || !icsk->icsk_retransmits ||
        icsk->icsk_retransmits > 16 || !icsk->icsk_backoff ||
        sk->sk_state != TCP_ESTABLISHED || !tp->snd_wnd ||
        tp->write_seq - tp->snd_nxt >= tp->mss_cache || tp->is_sack_reneg ||
        tp->sacked_out < 16 || tp->packets_out <= tp->sacked_out ||
        !tp->lost_out ||
        !tp->srtt_us || tp->bytes_acked < 16ULL * tp->mss_cache ||
        (ca->tail_flags & BRUTAL_TAIL_APP))
        return;

    // A burst can leave more than three holes. Only extend coverage
    // when Linux marked every hole lost and at least 15/16 arrived.
    holes = tp->packets_out - tp->sacked_out;
    if (holes > 3 && (holes > 32 || holes > tp->packets_out / 16 || tp->lost_out != holes))
        return;

    base = max_t(u32, __tcp_set_rto(tp), tcp_rto_min(sk));
    // Old SACKs alone never extend the retry count.
    quiet = tcp_jiffies32 - tp->rcv_tstamp;
    recent = quiet < icsk->icsk_rto;

    // A drained tail may stop generating ACKs when a retransmission is
    // lost. Allow the early cap on the first two quiet retries only.
    // Linux doubles after this callback. Keep later backoff unchanged.
    if (holes <= 3 && tp->sacked_out >= 64 && tp->lost_out == holes && quiet < 4U * HZ &&
        ((recent && icsk->icsk_retransmits <= 6) ||
         (!recent && icsk->icsk_retransmits <= 2 && tp->write_seq == tp->snd_nxt &&
          quiet <= 4U * base && icsk->icsk_rto <= 2U * base)))
        base = max_t(u32, (base + 1) / 2, tcp_rto_min(sk));

    if (icsk->icsk_retransmits > 6)
    {
        // Old SACKs do not prove that the peer is still reachable.
        // Only extend a nearly complete flight with confirmed losses.
        u32 floor;

        // Extend only a nearly drained head. Keep the old upper bound
        // for larger bursts and the same silence deadline for all flows.
        if ((icsk->icsk_retransmits > 13 && (holes > 3 || !recent)) ||
            tp->sacked_out < 64 || holes > tp->packets_out / 16 ||
            tp->lost_out != holes || quiet >= 24U * HZ)
            return;

        // Linux doubles after this callback. Space consecutive retries
        // by at least 1, 2 and 4 seconds as silence persists. Never
        // accelerate a timer that already backed off past these stages.
        floor = quiet < 8U * HZ ? (HZ + 1U) / 2 : (quiet < 16U * HZ ? HZ : 2U * HZ);
        base = max(base, floor);
        if (icsk->icsk_rto > 2ULL * base)
            return;
    }
    icsk->icsk_rto = min(icsk->icsk_rto, base);
}

// Temporarily use native thin-stream retries for small tails.
static void brutal_tail_state(struct sock *sk, u8 state)
{
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *ca = inet_csk_ca(sk);

    if (state == TCP_CA_Loss && READ_ONCE(sack_recovery))
        brutal_sack_timeout(sk);

    if (state == TCP_CA_Loss && sk->sk_state == TCP_ESTABLISHED &&
        tp->packets_out && tp->packets_out < 4 && tp->write_seq == tp->snd_nxt &&
        tp->bytes_acked >= 16ULL * tp->mss_cache && tp->snd_wnd &&
        !(ca->tail_flags & BRUTAL_TAIL_APP))
    {
        if (!tp->thin_lto)
        {
            tp->thin_lto = 1;
            ca->tail_flags |= BRUTAL_TAIL_LINEAR;
        }
        // Linux excludes initial slow start from tcp_stream_is_thin().
        // Brutal normally retains the infinite threshold indefinitely.
        if (tp->snd_ssthresh == TCP_INFINITE_SSTHRESH)
        {
            tp->snd_ssthresh = MIN_CWND;
            ca->tail_flags |= BRUTAL_TAIL_THRESHOLD;
        }
        return;
    }

    if (ca->tail_flags & BRUTAL_TAIL_LINEAR)
        tp->thin_lto = 0;
    if ((ca->tail_flags & BRUTAL_TAIL_THRESHOLD) && tp->snd_ssthresh == MIN_CWND)
        tp->snd_ssthresh = TCP_INFINITE_SSTHRESH;
    ca->tail_flags &= BRUTAL_TAIL_APP;
}

static void brutal_release(struct sock *sk)
{
    brutal_tail_state(sk, TCP_CA_Open);
    brutal_group_leave(inet_csk_ca(sk));
    brutal_sockopt_uninstall(sk);
}

#if LINUX_VERSION_CODE >= KERNEL_VERSION(6, 10, 0)
static void brutal_main(struct sock *sk, u32 ack, int flag, const struct rate_sample *rs)
#else
static void brutal_main(struct sock *sk, const struct rate_sample *rs)
#endif
{
    struct tcp_sock *tp = tcp_sk(sk);
    struct brutal *brutal = inet_csk_ca(sk);

    u32 epoch, slot;

    // Cumulative progress can occur even on an invalid delivery-rate
    // sample. One leading hole is eligible at most once before it advances.
    if (tp->snd_una != brutal->last_una || !brutal->progress_us)
    {
        brutal->last_una = tp->snd_una;
        brutal->progress_us = (u32)tp->tcp_mstamp;
    }

    // Ignore invalid rate samples
    if (rs->delivered < 0 || rs->interval_us <= 0)
        return;

    if (rs->losses >= 2 || tp->lost_out > tp->retrans_out + 1)
        brutal->burst = min_t(u32, 128, max_t(u32, rs->losses, tp->lost_out));
    else if (rs->acked_sacked >= brutal->burst)
        brutal->burst = 0;
    else
        brutal->burst -= rs->acked_sacked;

    epoch = div_u64(tp->tcp_mstamp, EPOCH_US);
    slot = epoch % PKT_INFO_SLOTS;

    advance_slots(brutal, epoch);
    brutal->slots[slot].acked += rs->acked_sacked;
    brutal->slots[slot].losses += rs->losses;

    brutal_update_sample(sk, rs);
}

static u32 brutal_undo_cwnd(struct sock *sk)
{
    return tcp_sk(sk)->snd_cwnd;
}

static u32 brutal_ssthresh(struct sock *sk)
{
    return tcp_sk(sk)->snd_ssthresh;
}

struct tcp_congestion_ops tcp_brutal_ops = {
    .flags = TCP_CONG_NON_RESTRICTED,
    .name = "brutal",
    .owner = THIS_MODULE,
    .init = brutal_init,
    .release = brutal_release,
    .set_state = brutal_tail_state,
    .cong_control = brutal_main,
    .undo_cwnd = brutal_undo_cwnd,
    .ssthresh = brutal_ssthresh,
#ifdef BRUTAL_HAVE_TSO_SEGS
    .tso_segs = brutal_tso_segs,
#else
    .min_tso_segs = brutal_min_tso_segs,
#endif
};

static int __init brutal_register(void)
{
    int ret;

    BUILD_BUG_ON(sizeof(struct brutal) > ICSK_CA_PRIV_SIZE);
    BUILD_BUG_ON(sizeof(struct brutal_params) != 20);

    brutal_sockopt_init();
    ret = brutal_rules_init();
    if (ret)
        return ret;
    ret = tcp_register_congestion_control(&tcp_brutal_ops);
    if (ret)
        brutal_rules_exit();
    return ret;
}

static void __exit brutal_unregister(void)
{
    tcp_unregister_congestion_control(&tcp_brutal_ops);
    brutal_rules_exit();
}

module_init(brutal_register);
module_exit(brutal_unregister);

MODULE_AUTHOR("The Hysteria Project");
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("TCP Brutal");
MODULE_VERSION(__stringify(BRUTAL_VERSION_MAJOR) "." __stringify(BRUTAL_VERSION_MINOR) "." __stringify(BRUTAL_VERSION_PATCH));
