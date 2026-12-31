"""Model the 109/89/20 sample with an assumed 400 ms base RTO."""
from pathlib import Path
import runpy
import subprocess
import tempfile
import sys

root = Path(__file__).resolve().parents[2]
test = runpy.run_path(str(root/'bench'/'test-core18.py'))
base = (Path(sys.argv[1]).read_text() if len(sys.argv)>1 else
        subprocess.check_output(['git','show','v2.0.22:brutal_cc.c'],cwd=root,text=True))
def body(cc):
    start = cc.index('static void brutal_sack_timeout')
    return cc[start:cc.index('\n}',start)+2]

src = test['stub'].replace('__tcp_set_rto(tp) 300U','__tcp_set_rto(tp) 400U')
src += test['flags'] + '\n' + body(base).replace('brutal_sack_timeout','original')
src += '\n' + body(test['cc']) + r"""
#include <stdio.h>
int main(void) {
    struct sock s={.sk_state=TCP_ESTABLISHED,.packets_out=109,.sacked_out=89,
        .lost_out=20,.snd_wnd=3880192,.bytes_acked=65536,.mss_cache=1448,
        .icsk_retransmits=1,.icsk_backoff=1,.icsk_ca_state=TCP_CA_Loss,
        .icsk_rto=800,.srtt_us=180000*8,.rcv_tstamp=tcp_jiffies32-1200};
    struct sock a=s,b=s;
    original(&a);
    brutal_sack_timeout(&b);
    printf("109/89/20 next RTO after doubling: original=%u ms candidate=%u ms\n",
        a.icsk_rto*2,b.icsk_rto*2);
    assert(a.icsk_rto==800 && b.icsk_rto==200);
    s.rcv_tstamp=tcp_jiffies32-4000;
    brutal_sack_timeout(&s);
    assert(s.icsk_rto==800);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    exe = Path(tmp)/'replay'
    subprocess.run(['cc','-x','c','-std=c11','-o',exe,'-'],input=src,text=True,check=True)
    subprocess.run([exe],check=True)
