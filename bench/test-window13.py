"""Compile the actual adaptive pacing function with scalar test inputs."""
from pathlib import Path
import subprocess
import tempfile

src = (Path(__file__).resolve().parents[1] / "brutal_cc.c").read_text()
body = src[src.index("static u64 brutal_guard_rate"):src.index("void brutal_update_rate")]
stub = """
#include <stdint.h>
#include <assert.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define div_u64(a,b) ((a)/(b))
#define min(a,b) ((a)<(b)?(a):(b))
#define max(a,b) ((a)>(b)?(a):(b))
#define USEC_PER_SEC 1000000
"""
test = """
int main(void) {
    const u64 rate=180000000;
    #define run(loss,wnd,used,sack,age) brutal_guard_rate(rate,24000000,200000,loss,wnd,1448,used,sack,age)
    assert(run(50,0,0,32,200000)==rate);
    assert(run(50,64000000,60000000,9999,200000)==rate);
    assert(run(50,32000000,7000000,888,100000)==rate);
    assert(run(0,32000000,24000000,8192,200000)==rate);
    assert(run(50,32000000,24000000,0,200000)==rate);
    assert(run(50,32000000,24000000,8192,0)==106666666);
    assert(run(50,32000000,24000000,8192,100000)==91428571);
    assert(run(50,4000000,3500000,1000,100000)==rate/4);
    u64 prev=0;
    for(u32 i=60;i<=100;i++) {
        u64 v=run(i,32000000,24000000,8192,100000);
        assert(v>=prev && v<=rate);
        prev=v;
    }
    assert(prev==rate);
    return 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    binary = Path(tmp) / "guard"
    subprocess.run(["cc","-x","c","-std=c11","-Wall","-Werror","-o",str(binary),"-"],
                   input=stub+body+test, text=True, check=True)
    subprocess.run([binary],check=True)
print("adaptive receive window guard OK")
