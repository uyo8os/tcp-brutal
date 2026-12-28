#!/usr/bin/env bash
# Run in an empty Debian trixie container with the repository at $PLUS.
set -euo pipefail
: "${PLUS:?path to LF checkout with tags}"
mkdir /lab
cd /lab
mkdir -p guest bench new/bench
for pair in ten:v2.0.12 twelve:v2.0.14; do
    v=${pair%:*}
    mkdir "$v"
    if [ -f "$PLUS/$v/brutal.h" ]; then cp "$PLUS/$v"/{Makefile,brutal.h,brutal*.c} "$v/"; else git -C "$PLUS" archive "${pair#*:}" -- Makefile brutal.h brutal_cc.c brutal_repair.c brutal_rules.c brutal_sockopt.c | tar -xC "$v"; fi
    (cd "$v"; make -s -j3 KERNEL_DIR=$(echo /lib/modules/*/build))
    cp "$v/brutal.ko" "guest/$v.ko"
done
cp "$PLUS"/{Makefile,.clang-format,brutal.h,brutal*.c} new/
cp "$PLUS"/bench/{vod.c,test-dual.py,test-window13.py} new/bench/
cp "$PLUS"/bench/{arrival.c,loss.c} bench/

export KERNEL_DIR=$(echo /lib/modules/*/build)
sed -i 's/\r$//' new/*.{c,h} new/Makefile new/bench/* bench/* new/.clang-format
(cd new && make -j3 -s && python3 bench/test-dual.py && python3 bench/test-window13.py)
cp new/brutal.ko guest/new.ko
gcc -static -Wall -Werror -O2 new/bench/vod.c -o guest/vod
cp new/brutal.h bench/
sed -i '/static void incoming/s/const struct sk_buff/struct sk_buff/' bench/arrival.c
echo 'obj-m := arrival.o' >bench/Makefile
make -s -C "$KERNEL_DIR" M=/lab/bench modules
cp bench/arrival.ko guest/
sed -i 's/int size = 64 << 20;/int size = (tx ? (getenv("MANY") ? 2 : 32) : atoi(getenv("RX_MIB"))) << 20;/;s/size != (128 << 20)/size != ((tx ? (getenv("MANY") ? 4 : 64) : 2 * atoi(getenv("RX_MIB"))) << 20)/' bench/loss.c
for sec in 5 60; do gcc -static -O2 -Wall -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=$sec bench/loss.c -o guest/flow$sec; done
cd guest
mkdir -p bin dev sys proc tmp run/netns etc var/run
cp /bin/busybox bin/
ln -sf busybox bin/sh
for x in ip tc ethtool; do
 cp $(which $x) bin/$x-full
 ldd bin/$x-full | awk '/=> \//{print $3}' | xargs cp --parents -t .
done
cp --parents /lib64/ld-linux-x86-64.so.2 .
for x in veth tcp_bbr sch_netem; do xzcat $(find /lib/modules -name $x.ko.xz) >$x.ko; done
cp /boot/vmlinuz-* /lab/kernel
sha256sum new.ko ten.ko twelve.ko
sed 's/\r$//' "$PLUS/bench/adaptive13-init" >init
chmod +x init
find . | cpio -o -H newc >/lab/pair.img
cd /lab
sed -e 's/size = 32 << 20/size = (tx ? 32 : 4) << 20/' new/bench/vod.c >vod4.c
gcc -static -O2 -Wall -Werror vod4.c -o guest/vod
cd guest
sed -i 's/bbr ten twelve off new/off new/;s/new off twelve ten bbr/new off/;s/off twelve bbr new ten/new off/' init
sha256sum new.ko
find . | cpio -o -H newc >/lab/small.img
