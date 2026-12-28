#!/bin/bash
set -euo pipefail
cd /lab
mkdir edge-test
cp -r guest/. edge-test/
cd edge-test
gcc -static -O2 -Wall -Werror /new/bench/core18/edge.c -o edge
sed -i '/^ipf=/,$d' init
cat >> init <<'EOF'
ip link set lo up
insmod /tcp_bbr.ko
insmod /new.ko
test "$(cat /sys/module/brutal/parameters/features)" = 0
/edge
rmmod brutal
echo COMPLETE
poweroff -f
EOF
find . | cpio -o -H newc >/lab/edge.img
cd ..
timeout 90 qemu-system-x86_64 -accel tcg -cpu max -m 768 -smp 1 -display none -serial stdio -nic none -no-reboot -kernel kernel -initrd edge.img -append "console=ttyS0 quiet panic=1" </dev/null | tee edge.log
grep -q COMPLETE edge.log
