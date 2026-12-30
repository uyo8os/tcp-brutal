#!/bin/bash
set -eu
cd /v21
python3 - <<'PY'
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
a = Path("bench/test-core18.py").resolve()
ns={"__file__":str(a)}
exec(a.read_text().split("with TemporaryDirectory()")[0],ns)
def func(p,label):
    src=Path(p+"/brutal_cc.c").read_text()
    return src[src.index("static void brutal_sack_timeout"):src.index("// Temporarily use native")].replace("brutal_sack_timeout",label)
src=ns["stub"]+ns["flags"]+"\n"+func("/new","v20")+func("/v21","v21")+r"""
#include <stdio.h>
int main(void) {
 unsigned n=0, changes=0;
 unsigned rtos[]={199,200,300,400,599,600,601,1200,2000,4000};
 unsigned stamps[]={0,199,200,300,399,400,599,600,601,999,1199,1200,1201,2000,3999,4000,7999,8000,16000,24000};
 for(unsigned count=0;count<=17;count++)
 for(unsigned ri=0;ri<10;ri++)
 for(unsigned si=0;si<20;si++)
 for(unsigned sacks=15;sacks<140;sacks+=4)
 for(unsigned h=1;h<=7;h++)
 for(unsigned mask=0;mask<16;mask++){
   struct sock x={.sk_state=TCP_ESTABLISHED,.packets_out=sacks+h,.sacked_out=sacks,
     .bytes_acked=65536,.snd_wnd=(mask&1)?0:60000000,.mss_cache=1000,
     .icsk_backoff=2,.icsk_rto=rtos[ri],.icsk_ca_state=TCP_CA_Loss,.write_seq=(mask&2)?1:0,
     .icsk_retransmits=count,.lost_out=h-!!(mask&4),.srtt_us=1600000,
     .is_sack_reneg=!!(mask&8),.rcv_tstamp=tcp_jiffies32-stamps[si]};
   struct sock y=x;
   v20(&x);v21(&y); ++n;
   if(count>=3)assert(x.icsk_rto==y.icsk_rto);
   if(x.icsk_rto!=y.icsk_rto){
    ++changes;
    assert(count>=1&&count<=2&&h<=3&&sacks>=64&&!mask&&stamps[si]>=rtos[ri]&&stamps[si]<=1200&&rtos[ri]<=600);
    assert(y.icsk_rto<x.icsk_rto);
   }
 }
 printf("%u cases, %u earlier\n",n,changes);
}
"""
with TemporaryDirectory() as out:
    exe = out + "/diff21"
    subprocess.run(["cc","-O2","-x","c","-o",exe,"-"],input=src,text=True,check=True)
    subprocess.run([exe],check=True)
PY
