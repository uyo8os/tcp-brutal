"""Compile the actual backpressure and pacing branches with boundary inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess

root = Path(__file__).resolve().parents[1]
sock = (root / 'brutal_sockopt.c').read_text()
cc = (root / 'brutal_cc.c').read_text()
callback = sock[sock.index('static bool brutal_stream_memory_free'):sock.index('// Prepare the proto tables')]
pacing = cc[cc.index('    // With a single sender'):cc.index('    // Spread the last fraction')]
tail = cc[cc.index('static void brutal_sack_timeout'):cc.index('static void brutal_release')]
flags = '\n'.join(x for x in (root / 'brutal.h').read_text().splitlines()
                  if x.startswith('#define BRUTAL_TAIL_'))
stub = """
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
typedef uint32_t u32;
typedef int32_t s32;
typedef uint64_t u64;
#define READ_ONCE(x) (x)
#define tcp_sk(x) (x)
#define inet_csk(x) (x)
#define _TRANSP_V6_H
#define AF_INET6 10
#define TCP_CA_Loss 4
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
#define clamp_t(t,a,b,c) min(max((t)(a),(b)),(c))
#define USEC_PER_SEC 1000000U
#define div_u64(a,b) ((a)/(b))
typedef uint8_t u8;
#define TCP_ESTABLISHED 1
#define TCP_INFINITE_SSTHRESH 0x7fffffff
#define MIN_CWND 4
#define inet_csk_ca(sk) (&(sk)->ca)
#define max_t(t,a,b) max((t)(a),(t)(b))
#define inet_connection_sock sock
#define __tcp_set_rto(tp) 300U
#define tcp_rto_min(sk) 200U
static bool sack_recovery = true;
#define HZ 1000U
#define tcp_jiffies32 5000U
struct brutal { u8 tail_flags; };
struct sock {
    struct brutal ca;
    u32 icsk_backoff,icsk_rto,is_sack_reneg,srtt_us,rcv_tstamp;
    u32 sk_state,packets_out,bytes_acked,thin_lto,snd_ssthresh;
    unsigned long sk_pacing_rate;
    u32 sk_family,notsent_lowat,write_seq,snd_nxt,sacked_out,tcp_mstamp,
        snd_wnd,mss_cache,lost_out,retrans_out,icsk_retransmits,icsk_ca_state;
};
#define tcp_sock sock
struct proto { bool (*stream_memory_free)(const struct sock *, int); };
static struct proto tcp_prot,tcpv6_prot;
static bool deny(const struct sock *sk,int wake) {return false;}
struct group { unsigned members; };
struct ca {struct group *group; u32 progress_us,pressure;};
"""
cases = """
static u64 brutal_effective_rate(const struct ca *ca) {return 9000000;}
static u64 pace(struct sock *sk,struct ca *brutal,u32 loss) {
    const struct sock *tp=sk;
    u32 rtt=200000,base=200000;
    u64 rate=12000000;
""" + pacing + """
    return rate;
}
int main(void) {
    struct sock h={.sk_state=TCP_ESTABLISHED,.packets_out=1823,.sacked_out=1820,
                   .bytes_acked=65536,.snd_wnd=64000000,.mss_cache=1000,
                   .icsk_backoff=2,.icsk_rto=1200,.icsk_ca_state=TCP_CA_Loss,
                   .icsk_retransmits=2,.lost_out=3,.srtt_us=1600000};
    sack_recovery=false;
    brutal_tail_state(&h,TCP_CA_Loss);
    assert(h.icsk_rto==1200);
    sack_recovery=true;
    brutal_tail_state(&h,TCP_CA_Loss);
    assert(h.icsk_rto==300 && h.icsk_backoff==2 && h.icsk_retransmits==2 && !h.thin_lto);
    h.icsk_rto=1200;
#define SKIP(field,value) do { struct sock k=h; k.field=value; brutal_tail_state(&k,TCP_CA_Loss); assert(k.icsk_rto==1200); } while(0)
    SKIP(icsk_retransmits,0);
    SKIP(icsk_retransmits,14);
    SKIP(icsk_retransmits,17);
    SKIP(sacked_out,1819);
    SKIP(sacked_out,1823);
    SKIP(is_sack_reneg,1);
    SKIP(ca.tail_flags,BRUTAL_TAIL_APP);
    SKIP(snd_wnd,0);
    SKIP(write_seq,1000);
    SKIP(icsk_ca_state,0);
    struct sock partial=h;
    partial.write_seq=56;
    brutal_tail_state(&partial,TCP_CA_Loss);
    assert(partial.icsk_rto==300);
    struct sock burst=h;
    burst.packets_out=1077;burst.sacked_out=1068;burst.lost_out=9;
    burst.icsk_retransmits=6;
    brutal_tail_state(&burst,TCP_CA_Loss);
    assert(burst.icsk_rto==300);
    burst.icsk_rto=1200;burst.lost_out=8;
    brutal_tail_state(&burst,TCP_CA_Loss);
    assert(burst.icsk_rto==1200);
    burst.packets_out=64;burst.sacked_out=56;
    brutal_tail_state(&burst,TCP_CA_Loss);
    assert(burst.icsk_rto==1200);
    burst.packets_out=1077;burst.sacked_out=1044;burst.lost_out=33;
    brutal_tail_state(&burst,TCP_CA_Loss);
    assert(burst.icsk_rto==1200);
    struct sock dense=h;
    dense.packets_out=108;dense.sacked_out=89;dense.lost_out=19;
    dense.icsk_rto=400;dense.rcv_tstamp=tcp_jiffies32-400;
    struct sock replay=dense;
    unsigned age=400;
    for (unsigned i=1;i<=4;++i) {
        replay.icsk_retransmits=i;
        replay.rcv_tstamp=tcp_jiffies32-age;
        brutal_tail_state(&replay,TCP_CA_Loss);
        replay.icsk_rto*=2;
        age+=replay.icsk_rto;
    }
    assert(age==2400);
#define DENSE(field,value,expect) do { struct sock k=dense; k.field=value; brutal_tail_state(&k,TCP_CA_Loss); assert(k.icsk_rto==(expect)); } while(0)
    DENSE(icsk_retransmits,5,300);
    DENSE(icsk_retransmits,6,400);
    DENSE(rcv_tstamp,tcp_jiffies32-4000,400);
    DENSE(lost_out,18,400);
    DENSE(write_seq,1,400);
    dense.sacked_out=86;dense.lost_out=22;
    DENSE(icsk_retransmits,1,400);
    // 18 missing segments out of 1576 in the historical 113s stall.
    struct sock d=h;
    d.packets_out=1576;d.sacked_out=1558;d.lost_out=18;
    d.icsk_retransmits=7;
#define STAGE(ms,prior,expected) do { struct sock k=d; k.rcv_tstamp=tcp_jiffies32-(ms); k.icsk_rto=(prior); brutal_tail_state(&k,TCP_CA_Loss); assert(k.icsk_rto==(expected) && k.icsk_backoff==d.icsk_backoff && k.icsk_retransmits==d.icsk_retransmits); } while(0)
    sack_recovery=false;
    STAGE(7999,600,600);
    sack_recovery=true;
    STAGE(7999,600,500);
    STAGE(8000,1000,1000);
    STAGE(15999,2000,1000);
    STAGE(16000,2000,2000);
    d.icsk_retransmits=13;
    STAGE(23999,4000,2000);
    STAGE(24000,4000,4000);
    STAGE(0,8000,8000);
    d.icsk_retransmits=14;
    STAGE(9000,2000,2000);
    d.icsk_retransmits=7;d.lost_out=17;
    STAGE(5000,600,600);
    d.packets_out=46;d.sacked_out=45;d.lost_out=1;
    STAGE(5000,600,600);
    d.sacked_out=0;
    STAGE(5000,600,600);
    d.packets_out=218;d.sacked_out=215;d.lost_out=3;
    d.icsk_retransmits=1;
    STAGE(600,600,200);
    STAGE(1201,600,300);
    STAGE(1200,1200,300);
    d.write_seq=584;
    STAGE(600,600,200);
    d.packets_out=431;d.sacked_out=414;d.lost_out=17;d.write_seq=136;
    STAGE(600,600,200);
    d.write_seq=1000;
    STAGE(600,600,600);
    d.write_seq=136;d.lost_out=16;
    STAGE(600,600,600);
    d.lost_out=17;d.icsk_retransmits=2;
    STAGE(1200,600,200);
    STAGE(1201,600,300);
    d.icsk_retransmits=3;
    STAGE(300,600,300);
    d.packets_out=218;d.sacked_out=215;d.lost_out=3;
    d.write_seq=0;
    d.icsk_retransmits=2;
    STAGE(1000,400,200);
    d.icsk_retransmits=3;
    STAGE(1200,400,300);
    d.icsk_retransmits=4;
    STAGE(1600,600,300);
    STAGE(200,600,200);
    // Early caps must not trigger a longer fourth interval.
    d.icsk_retransmits=5;
    STAGE(2000,600,300);
    STAGE(200,600,200);
    d.icsk_retransmits=6;
    STAGE(599,600,200);
    STAGE(600,600,300);
    STAGE(3999,600,300);
    STAGE(4000,600,300);
    d.icsk_retransmits=14;
    STAGE(999,1000,500);
    STAGE(1000,1000,1000);
    STAGE(12000,2000,2000);
    d.icsk_retransmits=16;
    STAGE(999,1000,500);
    STAGE(23999,4000,4000);
    STAGE(24000,4000,4000);
    d.lost_out=2;
    STAGE(999,1000,1000);
    STAGE(12000,2000,2000);
    d.lost_out=3;d.icsk_retransmits=17;
    STAGE(999,1000,1000);
    STAGE(12000,2000,2000);
    struct sock t={.sk_state=TCP_ESTABLISHED,.packets_out=3,.bytes_acked=16000,
                   .snd_wnd=64000,.mss_cache=1000,.snd_ssthresh=TCP_INFINITE_SSTHRESH};
    brutal_tail_state(&t,TCP_CA_Loss);
    brutal_tail_state(&t,TCP_CA_Loss);
    assert(t.thin_lto && t.snd_ssthresh==MIN_CWND);
    brutal_tail_state(&t,0);
    assert(!t.thin_lto && !t.ca.tail_flags && t.snd_ssthresh==TCP_INFINITE_SSTHRESH);
    t.packets_out=4;
    brutal_tail_state(&t,TCP_CA_Loss);
    assert(!t.thin_lto);
    t.packets_out=1;t.write_seq=1;
    brutal_tail_state(&t,TCP_CA_Loss);
    assert(!t.thin_lto);
    t.write_seq=0;t.thin_lto=1;
    brutal_tail_state(&t,TCP_CA_Loss);
    brutal_tail_state(&t,0);
    assert(t.thin_lto);
    t.thin_lto=0;t.ca.tail_flags=BRUTAL_TAIL_APP;
    brutal_tail_state(&t,TCP_CA_Loss);
    assert(!t.thin_lto);
    struct sock s={.sk_pacing_rate=12500000,.write_seq=262144};
    assert(!brutal_stream_memory_free(&s,0));
    s.write_seq--;
    assert(brutal_stream_memory_free(&s,0));
    assert(!brutal_stream_memory_free(&s,1));
    s.write_seq=131071;
    assert(brutal_stream_memory_free(&s,1));
    s.snd_wnd=4U<<20;
    s.write_seq=1048575;
    assert(brutal_stream_memory_free(&s,0));
    assert(!brutal_stream_memory_free(&s,1));
    s.write_seq++;
    assert(!brutal_stream_memory_free(&s,0));
    s.snd_wnd=2U<<20;s.write_seq=524288;
    assert(!brutal_stream_memory_free(&s,0));
    s.snd_wnd=16U<<20;
    s.sk_pacing_rate=~0UL;
    s.write_seq=2097152;
    assert(!brutal_stream_memory_free(&s,0));
    s.notsent_lowat=4000000;
    assert(brutal_stream_memory_free(&s,0));
    tcp_prot.stream_memory_free=deny;
    assert(!brutal_stream_memory_free(&s,0));
    s.sk_family=AF_INET6;
    s.notsent_lowat=0;
    s.write_seq=128;s.snd_nxt=UINT32_MAX-127;
    assert(brutal_stream_memory_free(&s,0));
    tcpv6_prot.stream_memory_free=deny;
    assert(!brutal_stream_memory_free(&s,0));
    struct ca ca={0};
    struct group g={2};
    s.mss_cache=1448;s.snd_wnd=3200000;s.sacked_out=32;
    s.tcp_mstamp=50000;
    assert(pace(&s,&ca,10)==12000000);
    s.sacked_out=277;
    assert(pace(&s,&ca,29)==12000000);
    assert(pace(&s,&ca,30)==8000000);
    assert(pace(&s,&ca,40)==6400000);
    assert(pace(&s,&ca,50)==5333333);
    assert(pace(&s,&ca,100)==5333333);
    s.sacked_out=553;
    assert(pace(&s,&ca,10)==8000000);
    assert(pace(&s,&ca,0)==12000000);
    ca.group=&g;
    assert(pace(&s,&ca,10)==12000000);
    g.members=1;
    s.tcp_mstamp=1000;
    assert(pace(&s,&ca,30)==9000000);
    assert(pace(&s,&ca,29)==12000000);
    s.tcp_mstamp=50000;
    s.snd_nxt=0;s.write_seq=131072;
    assert(pace(&s,&ca,30)==8000000);
    s.write_seq++;
    assert(pace(&s,&ca,30)==8000000);
    s.write_seq=65536;
    s.lost_out=1;
    assert(pace(&s,&ca,50)==12000000);
    assert(pace(&s,&ca,10)==12000000);
    s.retrans_out=1;
    s.icsk_retransmits=1;
    assert(pace(&s,&ca,10)==12000000);
    s.icsk_retransmits=0;s.icsk_ca_state=TCP_CA_Loss;
    assert(pace(&s,&ca,10)==12000000);
    s.icsk_ca_state=0;s.snd_wnd=5824;
    assert(pace(&s,&ca,10)==12000000);
    s.snd_wnd=1000000;
    assert(pace(&s,&ca,10)==4000000);
    s.tcp_mstamp=49999;
    assert(pace(&s,&ca,10)==12000000);
}
"""
with TemporaryDirectory() as tmp:
    exe = Path(tmp) / 'core'
    subprocess.run(['cc','-x','c','-std=c11','-Wall','-Werror','-o',exe,'-'],
                   input=stub+flags+'\n'+tail+callback+cases,text=True,check=True)
    subprocess.run([exe],check=True)
print('core backpressure and recovery pacing OK')
