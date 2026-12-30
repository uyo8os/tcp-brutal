"""Exercise the actual per-peer controller independently of the kernel clock."""
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
cc = (root / "brutal_cc.c").read_text()
h = (root / "brutal.h").read_text()
src = """
#include <assert.h>
#include <stdint.h>
#include <stdbool.h>
typedef uint64_t u64;
typedef uint32_t u32;
typedef int spinlock_t;
struct hlist_node { int dummy; };
struct in6_addr { u32 addr[4]; };
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
#define min_t(t,a,b) min(a,b)
#define max_t(t,a,b) max(a,b)
#define clamp_t(t,v,l,h) min(max(v,l),h)
#define div_u64(n,d) ((n)/(d))
#define div64_u64 div_u64
#define U64_MAX UINT64_MAX
#define READ_ONCE(x) (x)
#define spin_lock_bh(x) ((void)0)
#define spin_unlock_bh(x) ((void)0)
#define USEC_PER_SEC 1000000
""" + "\n".join(l for l in h.splitlines() if l.startswith(("#define MIN_CWND ", "#define MIN_PACING_RATE ")))
src += "\n" + h[h.index("struct brutal_peer\n"):h.index("#define BRUTAL_PEER_BITS")]
src += """
struct brutal_group { u64 rate; };
struct brutal { struct brutal_peer *peer; struct brutal_group *group; u32 peer_generation; };
struct tcp_sock { u64 tcp_mstamp; u32 srtt_us,mss_cache,write_seq,snd_nxt,packets_out; };
struct sock { struct tcp_sock tcp; struct brutal ca; };
struct rate_sample { int acked_sacked, losses; };
#define inet_csk_ca(sk) (&(sk)->ca)
#define tcp_sk(sk) (&(sk)->tcp)
""" + cc[cc.index("static u64 brutal_peer_rate"):cc.index("static void brutal_update_sample")]
src += """
int main(void) {
    struct brutal_group g = {100000000};
    struct brutal_peer p = {.members=1}, other={.members=2};
    struct sock a = {{1,400000,1000,1,0,10},{&p,&g,0}}, b=a, c=a;
    struct rate_sample ok={1500,0}, loss={1500,600};
    c.ca.peer=&other;
    assert(brutal_peer_rate(&a,&ok)==U64_MAX);
    p.members=2;
    assert(brutal_peer_rate(&a,&ok)==U64_MAX);
    assert(brutal_peer_rate(&b,&ok)==12500000);
    assert(brutal_peer_rate(&b,&ok)==12500000);
    assert(brutal_peer_rate(&c,&ok)==U64_MAX && other.active==1);
    a.tcp.tcp_mstamp=b.tcp.tcp_mstamp=100001;
    u64 high=brutal_peer_rate(&a,&loss);
    assert(high>12500000 && brutal_peer_rate(&b,&loss)==high);
    a.tcp.tcp_mstamp+=100000;
    assert(brutal_peer_rate(&a,&ok)<high);
    assert(other.budget==25000000 && other.delivered==1500000);
    a.tcp.tcp_mstamp+=100000;
    assert(brutal_peer_rate(&a,&ok)==U64_MAX);
    g.rate/=2;
    assert(brutal_peer_rate(&a,&ok)==U64_MAX && p.budget==12500000);
    a.tcp.tcp_mstamp+=1000000;
    assert(brutal_peer_rate(&a,&ok)==U64_MAX && p.active==1 && p.previous==0);
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = tmp + "/test"
    subprocess.run(["cc", "-Wall", "-Werror", "-x", "c", "-o", exe, "-"], input=src, text=True, check=True)
    subprocess.run([exe], check=True)
print("Peer feedback, isolation, idle expiry and budget reset passed")
