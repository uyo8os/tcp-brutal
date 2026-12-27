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
typedef uint64_t u64;
typedef uint8_t u8;
struct sock { u8 icsk_pending; };
#define inet_csk(sk) (sk)
#define ICSK_TIME_REO_TIMEOUT 6
#define ICSK_TIME_LOSS_PROBE 5
struct list_head { void *prev, *next; };
struct brutal { struct repair *watch; };
struct tcp_sock { u32 snd_una, sacked_out, delivered, srtt_us, snd_nxt, snd_wnd; };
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
    struct tcp_sock h = {.snd_una=UINT_MAX-1, .snd_nxt=498, .snd_wnd=1024, .sacked_out=64};
    struct repair n = {0};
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
