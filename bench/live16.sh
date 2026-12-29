#!/bin/bash
# Run in a disposable Debian trixie build container with brutalctl from the matching build installed.
# Usage: bash bench/live16.sh /path/to/uncompressed/brutal.ko
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
k=$(modinfo -F vermagic "$1" | cut -d' ' -f1)
test -n "$k" && test -f "/boot/vmlinuz-$k"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp "$1" "$work/src.ko"
cp "$here/live16.c" "$work/traffic.c"
cp "$here/live16-init" "$work/init"
cd "$work"
mkdir -p guest/{bin,sbin,lib,proc,sys,dev,tmp,etc/modprobe.d,etc/modules-load.d,lib/modules/$k}
cd guest
cp /bin/busybox bin/
ln -sf busybox bin/sh
for x in kmod tc ethtool brutalctl; do cp "$(which $x)" bin/$x; ldd bin/$x | awk '/=> \//{print $3}' | xargs -r cp --parents -t .; done
cp bin/tc sbin/tc
cp --parents /lib64/ld-linux-x86-64.so.2 .
ln -sf ../bin/kmod sbin/modprobe
for x in virtio_blk sch_netem; do xzcat $(find "/lib/modules/$k" -name "$x.ko.xz") >$x.ko; done
modprobe -S "$k" --show-depends ext4 | while read -r action path rest; do
    if [ "$action" = insmod ]; then cp "$path" "lib/modules/$k/"; fi
done
cp "$work"/src.ko lib/modules/$k/brutal.ko
touch lib/modules/$k/{modules.order,modules.builtin,modules.builtin.modinfo}
depmod -b "$PWD" $k
cp /etc/modules-load.d/brutal.conf etc/modules-load.d/
gcc -static -Wall -Werror -O2 ../traffic.c -o traffic
cp ../init init; chmod +x init
find . | cpio -o -H newc >"$work"/initrd
if [ ! -e ../disk ]; then truncate -s 16M ../disk; mkfs.ext4 -q -F ../disk; fi
for phase in live restart off; do
timeout 150 qemu-system-x86_64 -m 512 -smp 2 -nic none -display none -serial stdio -no-reboot -drive file="$work"/disk,format=raw,if=virtio -kernel /boot/vmlinuz-$k -initrd "$work"/initrd -append "console=ttyS0 quiet panic=1 phase=$phase" </dev/null | tee "$work"/$phase.log
grep -q PASS-live16 "$work"/$phase.log
done
