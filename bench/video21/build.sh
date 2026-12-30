#!/bin/bash
# /v21 = tag v2.0.21, /fast = candidate, /bench = this directory
set -euo pipefail
mkdir -p /lab/guest
sed -i 's/\r$//' /v21/bench/core18/{init,build.sh,tail/diagnostics.patch} /v21/bench/vod.c
cd /lab/guest
export KERNEL_DIR=$(echo /lib/modules/*/build)
for a in "$@";do
 sed -i 's/\r$//' /$a/Makefile /$a/brutal*.c /$a/brutal*.h
 (cd /$a && make -sj4)
 cp /$a/brutal.ko "$a.ko"
done
if [ ! -e bin/busybox ];then
 sed -n '/^mkdir -p bin dev/,/^cp .*vmlinuz/p' /v21/bench/core18/build.sh |bash -e
fi
sed '/^cc=brutal/,$d' /v21/bench/core18/init >init
cat /bench/init >>init
chmod +x init
cp /v21/bench/vod.c vod.c
patch -p0 < /v21/bench/core18/tail/diagnostics.patch
patch -p0 < /bench/activity.patch
gcc -O2 -Wall -static vod.c -o vod
find . |cpio -o -H newc >/lab/image
