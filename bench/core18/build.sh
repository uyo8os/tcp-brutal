#!/bin/bash
# Run inside a disposable Debian 13 amd64 container (see CORE18.zh.md).
set -euo pipefail
mkdir /lab
cd /lab
mkdir guest
export KERNEL_DIR=$(echo /lib/modules/*/build)
versions=(old new)
tail_run=0
if [ "${COMPARE18:-0}" = tail ]; then
    tail_run=1
    COMPARE18=1
fi
if [ "${COMPARE18:-0}" = 1 ]; then versions+=(prev); fi
for version in "${versions[@]}"; do
    (cd "/$version"; make -s -j4)
    cp "/$version/brutal.ko" "guest/$version.ko"
done
sha256sum guest/{new,old}.ko
cp /new/bench/core18/{init,run,batch,report.py} .
cp /new/bench/{loss.c,vod.c} .
if [ "$tail_run" = 1 ]; then
    patch -p0 < /new/bench/core18/tail/diagnostics.patch
fi
patch -p0 < /new/bench/core18/workloads.patch
mv loss.c flow.c
for sec in 20 60; do
    gcc -static -O2 -Wall -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=$sec flow.c -o guest/flow$sec
done
gcc -static -O2 -Wall vod.c -o guest/vod
cp init guest/init
cd guest
mkdir -p bin dev sys proc tmp run/netns etc var/run
cp /bin/busybox bin/
ln -s busybox bin/sh
for x in ip tc ethtool; do
    cp "$(command -v "$x")" "bin/$x-full"
    ldd "bin/$x-full" | awk '/=> \//{print $3}' | xargs cp --parents -t .
done
cp --parents /lib64/ld-linux-x86-64.so.2 .
for x in veth tcp_bbr sch_netem llc stp bridge; do
    f=$(find /lib/modules -name "$x.ko.xz")
    if [ -n "$f" ]; then xzcat "$f" >"$x.ko"; fi
done
cp /boot/vmlinuz-* /lab/kernel
chmod +x init
find . | cpio -o -H newc >/lab/image
cd /lab
if [ "${COMPARE18:-0}" = 1 ]; then
    sha256sum guest/prev.ko
    cp /new/bench/core18/final/{batch,final.py,compare.py} .
    if [ "$tail_run" = 1 ]; then
        cp /new/bench/core18/tail/{batch,segments.py} .
    fi
    bash batch | tee batches.log
    bash /new/bench/core18/edge.sh
    sha256sum guest/{old,prev,new}.ko kernel image >SHA256SUMS
    python3 final.py
    if [ "$tail_run" = 1 ]; then python3 segments.py; fi
    python3 compare.py
    exit 0
fi
for mem in 448 1536; do bash run poor 10427 old "$mem" 20 & done
wait
for mem in 448 1536; do bash run poor 10427 new "$mem" 20 & done
wait
bash batch
python3 report.py
python3 render.py
test "$(wc -l <runs.csv)" -eq 30
