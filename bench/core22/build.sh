#!/bin/bash
set -euo pipefail
mkdir -p /lab/guest
cd /lab/guest
export KERNEL_DIR=$(echo /lib/modules/*/build)
for a in "$@";do
 (cd /$a && make -sj4)
 cp /$a/brutal.ko $a.ko
done
if [ ! -e bin/busybox ];then
 sed -n '/^mkdir -p bin dev/,/^cp .*vmlinuz/p' /v21/bench/core18/build.sh |bash -e
fi
for mod in sch_prio cls_u32; do
 xzcat "$(find /lib/modules -name "$mod.ko.xz" -print -quit)" >"$mod.ko"
done
sed '/^cc=brutal/,$d' /v21/bench/core18/init >init
cat /bench/init >>init
chmod +x init
gcc -O2 -Wall -static /bench/speed.c -o speed
find . |cpio -o -H newc >/lab/image
