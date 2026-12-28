"""Exercise the shipped dual progress functions with a synthetic clock and scoreboard.

This host test isolates the transitions. Kernel ownership and packet I/O are
covered separately by the QEMU runs. No module is loaded on the host.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import os
import subprocess

src = (Path(__file__).resolve().parents[1] / "brutal_repair.c").read_text()
state = src[src.index("struct repair\n"):src.index("static bool congested")]
stub = """
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <limits.h>
typedef uint32_t u32;
typedef uint16_t u16;
#define hweight16(v) __builtin_popcount((u16)(v))
#define after(a,b) ((int32_t)((b)-(a))<0)
static int retreats, relaxations, early_acks;
typedef uint64_t u64;
typedef uint8_t u8;
struct sock { u8 icsk_pending, icsk_retransmits; };
#define inet_csk(sk) (sk)
#define ICSK_TIME_REO_TIMEOUT 6
#define ICSK_TIME_LOSS_PROBE 5
struct list_head { void *prev, *next; };
struct brutal { struct repair *watch; };
struct tcp_sock { u32 snd_una, sacked_out, delivered, srtt_us, snd_nxt, snd_wnd, dsack_dups, segs_in; struct { u8 reo_wnd_steps; } rack; };
static unsigned long jiffies;
static int head_stalls;
#define atomic_inc(p) (++*(p))
#define usecs_to_jiffies(x) (((unsigned long)(x)+999)/1000)
#define time_before(a,b) ((long)((a)-(b))<0)
#define time_after(a,b) time_before(b,a)
#define time_after_eq(a,b) (!time_before(a,b))
#define min_t(t,a,b) ((t)(a)<(t)(b)?(t)(a):(t)(b))
#define clamp_t(t,x,l,h) ((t)(x)<(l)?(l):min_t(t,x,h))
"""
# Compile the actual admission and timer arbitration block. Queue ownership,
# IP output, and the final congestion/DSACK checks run in the guest only.
admission = src[src.index("    hol = !timeout"):src.index("    head = tcp_rtx_queue_head")]
state += """
#define max_t(t,a,b) ((t)(a)>(t)(b)?(t)(a):(t)(b))
#define ktime_get_ns() (jiffies*1000000ULL)
#define NSEC_PER_USEC 1000
#define div_u64(a,b) ((a)/(b))
static int sparse_skips, backoff_skips, rack_skips, accepted;
enum decision {D_spacing_wait,D_history_wait,D_age_wait,D_delay_wait,D_ack_wait,D_reo_wait,D_tlp_wait};
static void postpone(struct repair *r,enum decision why){r->held=why+1;}
static void admit(struct repair *r, struct tcp_sock *tp, bool shared, bool timeout) {
    bool ordinary, urgent, hol;
    u32 rtt=200000;
    struct sock *sk=r->sk;
""" + admission + """
    accepted++;
}
static void test_emergency(void) {
    struct sock sk={0};
    struct tcp_sock tp={.snd_una=12,.sacked_out=32,.snd_wnd=4000,.snd_nxt=1012};
    struct repair r={.sk=&sk,.una=12,.native_seq=12,.native_count=2,.blocked=true,
                     .sent_us=200000,.penalty=2,.resume_at=9000,.next_head=4000};
    jiffies=500;
    admit(&r,&tp,false,false);
    assert(!accepted && !severe_history(&r,false));
    struct repair isolated=r;
    isolated.sacked=64;
    isolated.sack_samples=2;
    assert(!severe_history(&isolated,false)); // penalty is still active
    isolated.penalty=0;
    assert(severe_history(&isolated,false) && !severe_history(&isolated,true));
    isolated.una++;
    assert(!severe_history(&isolated,false));
    isolated.una--;
    isolated.sacked=63;
    assert(!severe_history(&isolated,false));
    isolated.sacked=64;
    isolated.sack_samples=1;
    assert(!severe_history(&isolated,false));
    isolated.sack_samples=2;
    jiffies=399;
    admit(&isolated,&tp,false,false);
    assert(!accepted);
    jiffies=400;
    admit(&isolated,&tp,false,false);
    assert(accepted==1);
    accepted=0;
    jiffies=500;
    r.native_count=3;
    assert(severe_history(&r,false) && !severe_history(&r,true));
    r.native_count=2;
    r.repeated=0x1f;
    assert(severe_history(&r,false) && !severe_history(&r,true));
    jiffies=299;
    admit(&r,&tp,false,false);
    assert(!accepted);
    jiffies=300;
    admit(&r,&tp,false,false);
    assert(accepted==1 && r.penalty==2 && r.resume_at==9000);
    r.next_emergency=600;
    jiffies=500;
    admit(&r,&tp,false,false);
    jiffies=600;
    admit(&r,&tp,true,false);
    assert(accepted==1);
    r.native_count=3;
    admit(&r,&tp,true,false);
    assert(accepted==1);
    r.deep=7;
    assert(severe_history(&r,true));
    sk.icsk_pending=ICSK_TIME_REO_TIMEOUT;
    admit(&r,&tp,true,false);
    assert(r.held==D_reo_wait+1);
    sk.icsk_pending=ICSK_TIME_LOSS_PROBE;
    admit(&r,&tp,true,false);
    assert(accepted==1 && rack_skips==1);
    sk.icsk_pending=0;
    admit(&r,&tp,true,false);
    assert(accepted==2);
    tp.sacked_out=31;
    admit(&r,&tp,false,false);
    tp.sacked_out=32;
    tp.snd_una++;
    admit(&r,&tp,false,false);
    assert(accepted==2);
    r.stalled=r.waiting=r.confirmed_once=true;
    r.due=900;
    r.confirm_after=800;
    tp.segs_in=1;
    jiffies=799;
    admit(&r,&tp,false,true);
    assert(accepted==2);
    jiffies=800;
    admit(&r,&tp,false,true);
    assert(accepted==3);
    jiffies=0;
}
"""
# Exercise the exact historical-window veto, independently of packet I/O.
gate = src[src.index("        if (!confirm_rto"):src.index("        if (!r->confirmed_once)")]
state += """
#define discard_copy(r,why) false
static bool allowed(struct repair *r, struct tcp_sock *tp, bool shared, bool confirm_rto) {
    struct sock *sk=r->sk;
    bool timeout=sk->icsk_retransmits!=0;
""" + gate + """
    return true;
}
static void test_historical(void) {
    struct sock sk={.icsk_retransmits=2};
    struct repair r={.sk=&sk,.initial_reo=3,.waiting=true};
    struct tcp_sock t={.rack={3}};
    assert(allowed(&r,&t,false,true));
    assert(!allowed(&r,&t,false,false));
    assert(!allowed(&r,&t,true,true));
    sk.icsk_retransmits=3;
    assert(allowed(&r,&t,true,true));
    t.rack.reo_wnd_steps++;
    assert(!allowed(&r,&t,false,true));
    t.rack.reo_wnd_steps--;
    r.probes=24;
    assert(!allowed(&r,&t,false,true));
    r.confirmed_once=true;
    assert(allowed(&r,&t,false,true));
    r.attempts=1;
    assert(!allowed(&r,&t,false,true));
}
"""
test = """
static void tick(struct repair *r, struct tcp_sock *t, unsigned ms, unsigned n) {
    jiffies += ms;
    t->sacked_out += n;
    t->delivered += n;
    sample_head(r, t, 200000);
    // The kernel caller refreshes these after sampling.
    r->una = t->snd_una;
    r->delivered = t->delivered;
}
int main(void) {
    test_emergency();
    test_historical();
    struct tcp_sock h = {.snd_una=UINT_MAX-1, .snd_nxt=498, .snd_wnd=1024, .sacked_out=64};
    struct repair n = {0}, other = {0};
    for (int seq=1;seq<=2;seq++) {
        note_native(&n,seq,200000);
        jiffies+=200;
        note_native(&n,seq,200000);
        jiffies+=200;
        note_native(&n,seq,200000);
        assert(!clustered(&n));
    }
    note_native(&n,3,200000);
    assert(clustered(&n) && !clustered(&other));
    // Unrelated duplicate reports (even with RACK growth) have no
    // outstanding copy to penalize.
    h.dsack_dups++;
    h.rack.reo_wnd_steps=2;
    update_penalty(&n,&h,200000);
    assert(!n.penalty && !retreats);
    h.rack.reo_wnd_steps=1;
    n.feedback=true;
    n.feedback_until=jiffies+400;
    n.feedback_seq=h.snd_una-1;
    n.early_until=jiffies+150;
    update_penalty(&n,&h,200000);
    assert(early_acks==1 && n.penalty==1 && n.resume_at==jiffies+6400);
    h.dsack_dups++;
    update_penalty(&n,&h,200000);
    assert(n.penalty==1 && other.penalty==0);
    n.last_dsack=h.dsack_dups;
    jiffies=n.resume_at;
    h.rack.reo_wnd_steps=2;
    update_penalty(&n,&h,200000);
    assert(n.penalty==1 && retreats==1);
    n.penalized=false;
    n.feedback_until=jiffies+400;
    n.feedback_dsack=h.dsack_dups;
    h.dsack_dups++;
    update_penalty(&n,&h,200000);
    assert(n.penalty==1);
    h.rack.reo_wnd_steps=3;
    update_penalty(&n,&h,200000);
    assert(n.penalty==2 && n.resume_at==jiffies+12800);
    jiffies=n.decay_at;
    update_penalty(&n,&h,200000);
    jiffies=n.decay_at;
    update_penalty(&n,&h,200000);
    assert(!n.penalty && relaxations==2);
    note_native(&n,4,200000);
    assert(!clustered(&n));
    // Four separate repeats qualify only the following head. The
    // sliding history must also expire during active loss-free traffic.
    for (int seq=5;seq<9;seq++) {
        note_native(&other,seq,200000);
        jiffies+=120;
        note_native(&other,seq,200000);
        assert(!clustered(&other));
    }
    note_native(&other,9,200000);
    assert(clustered(&other) && !clustered(&n));
    for (int seq=10;seq<26;seq++) note_native(&other,seq,200000);
    assert(!clustered(&other));
    jiffies=ULONG_MAX-10;
    for (int k=0;k<5;k++) {
        h.dsack_dups++;
        other.feedback=true;
        other.feedback_seq=h.snd_una-1;
        other.penalized=false;
        other.early_until=jiffies+150;
        other.feedback_until=jiffies+400;
        update_penalty(&other,&h,200000);
        other.last_dsack=h.dsack_dups;
        assert(other.penalty==(k<3?k+1:3));
        assert(time_before(jiffies,other.resume_at));
        assert(other.resume_at-jiffies<=25600);
        jiffies=other.resume_at;
    }
    assert(!n.penalty);
    jiffies=0;
    n=(struct repair){0};
    note_native(&n,h.snd_una,200000);
    note_native(&n,h.snd_una,200000);
    assert(!repeat_ready(&n,&h,false));
    jiffies += 150;
    note_native(&n,h.snd_una,200000);
    assert(repeat_ready(&n,&h,false) && !repeat_ready(&n,&h,true));
    jiffies += 200;
    note_native(&n,h.snd_una,200000);
    assert(repeat_ready(&n,&h,true));
    jiffies += 801;
    note_native(&n,h.snd_una,200000);
    assert(!repeat_ready(&n,&h,false));
    h.snd_una += 3;
    assert(!repeat_ready(&n,&h,true));
    jiffies = 0;
    struct sock sk = {0};
    assert(!native_pending(&sk));
    sk.icsk_pending = ICSK_TIME_REO_TIMEOUT;
    assert(native_pending(&sk));
    sk.icsk_pending = ICSK_TIME_LOSS_PROBE;
    assert(native_pending(&sk));
    sk.icsk_pending = 1;  // normal retransmit timer
    assert(!native_pending(&sk));
    struct tcp_sock t = {.srtt_us=1600000, .snd_una=UINT_MAX, .delivered=UINT_MAX-3};
    struct repair r = {.una=t.snd_una, .delivered=t.delivered};
    struct brutal ca = {.watch=&r};
    jiffies = ULONG_MAX-100;
    r.una_at = jiffies;
    tick(&r,&t,140,7);
    assert(!brutal_head_blocked(&ca,&t));  // delivery counter wraps
    tick(&r,&t,10,1);
    assert(brutal_head_blocked(&ca,&t) && head_stalls == 1);
    tick(&r,&t,99,0);
    assert(brutal_head_blocked(&ca,&t));
    tick(&r,&t,1,0);
    assert(!brutal_head_blocked(&ca,&t)); // stale duplicate ACKs
    tick(&r,&t,20,1);
    assert(brutal_head_blocked(&ca,&t) && head_stalls == 1);
    assert(repair_head(&r,&t,200000));
    tick(&r,&t,249,0);
    assert(!brutal_head_blocked(&ca,&t) && repair_head(&r,&t,200000));
    tick(&r,&t,1,0);
    assert(!repair_head(&r,&t,200000));
    t.snd_una++; // cumulative ACK wraps before next timer tick
    assert(!brutal_head_blocked(&ca,&t));
    tick(&r,&t,20,10);
    tick(&r,&t,200,0);
    assert(!r.blocked);
    t.sacked_out--;
    tick(&r,&t,20,0);
    assert(!r.blocked);
    tick(&r,&t,20,20);
    assert(!r.blocked); // only one growth sample so far
    tick(&r,&t,20,1);
    assert(r.blocked && head_stalls == 2);
    t.sacked_out=0;
    tick(&r,&t,20,0);
    assert(!r.blocked);
    ca.watch=0;
    assert(!brutal_head_blocked(&ca,&t));
    return 0;
}
"""
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "states.c"
    path.write_text(stub + state + test)
    exe = Path(tmp) / "states"
    args = [os.environ.get("CC", "cc"), "-Wall", "-Wextra", "-Werror", "-std=c11"]
    if "SYSROOT" in os.environ:
        args.extend(["-static", "--sysroot=" + os.environ["SYSROOT"]])
    subprocess.run([*args, str(path), "-o", str(exe)], check=True)
    subprocess.run([exe], check=True)
print("dual-progress transitions OK")
