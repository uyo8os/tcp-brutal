#!/usr/bin/env bash
# Run in an empty Debian trixie container with the repository at $PLUS.
set -euo pipefail
: "${PLUS:?path to LF checkout with tags}"
mkdir /lab
cd /lab
mkdir -p guest bench new/bench
for pair in ten:v2.0.12 twelve:v2.0.14 prior:617df17; do
    v=${pair%:*}
    mkdir "$v"
    git -C "$PLUS" archive "${pair#*:}" -- Makefile brutal.h brutal_cc.c brutal_repair.c brutal_rules.c brutal_sockopt.c | tar -xC "$v"
    (cd "$v"; make -s -j3 KERNEL_DIR=$(echo /lib/modules/*/build))
    cp "$v/brutal.ko" "guest/$v.ko"
done
cp "$PLUS"/{Makefile,.clang-format,brutal.h,brutal*.c} new/
cp "$PLUS"/bench/{vod.c,test-dual.py} new/bench/
cp "$PLUS"/bench/{arrival.c,loss.c} bench/
cp "$PLUS"/bench/profile13.py .
export KERNEL_DIR=$(echo /lib/modules/*/build)
sed -i 's/\r$//' new/*.{c,h} new/Makefile new/bench/* bench/* new/.clang-format
(cd new && make -j3 -s && python3 bench/test-dual.py)
cp new/brutal.ko guest/new.ko
gcc -static -Wall -Werror -O2 new/bench/vod.c -o guest/vod
cp new/brutal.h bench/
sed -i '/static void incoming/s/const struct sk_buff/struct sk_buff/' bench/arrival.c
echo 'obj-m := arrival.o' >bench/Makefile
make -s -C "$KERNEL_DIR" M=/lab/bench modules
cp bench/arrival.ko guest/
sed -i 's/int size = 64 << 20;/int size = (getenv("MANY") ? 2 : 32) << 20;/;s/size != (128 << 20)/size != ((getenv("MANY") ? 4 : 64) << 20)/' bench/loss.c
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
ls -l *.ko
sed 's/\r$//' "$PLUS/bench/paired13-init" >init
chmod +x init
find . | cpio -o -H newc >/lab/pair.img
cd /lab
mkdir -p profile
cp new/{brutal*.c,brutal.h,Makefile} profile/
touch profile/.profile-only
python3 profile13.py profile
(cd profile && make -s -j2 KERNEL_DIR=$(echo /lib/modules/*/build))
cp profile/brutal.ko guest/profile.ko
gcc -static -O2 -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=20 bench/loss.c -o guest/flow20
cd guest
sed 's/for x in candidates/for x in scan_ns lock_ns copy_ns stats_ns locks retries max_lock candidates/;s/for alg in .*; do run/for alg in profile; do run/;s/for mode in .*; do/for mode in random multi repeat; do/' init >profile-init
mv profile-init init
chmod +x init
find . | cpio -o -H newc >/lab/profile.img
cd /lab
export KERNEL_DIR=$(echo /lib/modules/*/build)
for v in original hook silent; do
    mkdir -p "$v"
    cp new/{brutal*.c,brutal.h,Makefile} "$v/"
    case $v in
        original)
            cp prior/brutal*.c "$v/"
            sed -i '/        if (brutal->watch && READ_ONCE/,/            rate += rate \/ 2;/c\        rate += rate / 2;' "$v/brutal_cc.c";;
        hook)
            sed -i '/^    r = ca->watch;$/i\    return NF_ACCEPT;' "$v/brutal_repair.c";;
        silent)
            sed -i '/^static void record_decision(/{n;a\    return;
}' "$v/brutal_repair.c";;
    esac
    (cd "$v"; make -j2 -s)
    cp "$v/brutal.ko" "guest/$v.ko"
done
cd guest
sed -e 's/for mode in random multi repeat/for mode in random/' \
    -e 's/for alg in profile/for alg in $order/' \
    -e 's/bbr ten twelve off new/prior original bare hook silent active/' \
    -e 's/new off twelve ten bbr/active silent hook bare original prior/' \
    -e 's/off twelve bbr new ten/hook active prior silent bare original/' \
    -e 's/        off) insmod/        active) insmod \/new.ko redundancy=1 confirm_rto=1;;\n        bare) insmod/' \
    -e 's/scan_ns lock_ns copy_ns stats_ns locks retries max_lock //' init >ab-init
mv ab-init init
chmod +x init
grep -E 'order=|bare\)|active\)' init
find . | cpio -o -H newc >/lab/ablate.img
cp "$PLUS/bench/paired13-init" init
chmod +x init
cd /lab
sed -e 's/int size = (getenv("MANY") ? 2 : 32) << 20;/int size = (tx ? 32 : 64) << 20;/' -e 's/size != ((getenv("MANY") ? 4 : 64) << 20)/size != ((tx ? 64 : 128) << 20)/' bench/loss.c >wide.c
gcc -static -O2 -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=60 wide.c -o guest/flow60
cd guest
sed -i 's/\r$//;s/bbr ten twelve off new/ten off new/;s/new off twelve ten bbr/new off ten/;s/off twelve bbr new ten/off new ten/' init
find . | cpio -o -H newc >/lab/wide.img
cd /lab
cd guest
cp flow60 wide60
gcc -static -O2 -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=60 ../bench/loss.c -o flow60
sed -i 's/for alg in .*; do run/for alg in paced; do run/;s/for mode in .*; do/for mode in random burst repeat; do/;s/        off) insmod/        paced) insmod \/new.ko window_guard=1;;\n        off) insmod/' init
find . | cpio -o -H newc >/lab/paced.img
sed -i 's/for mode in random burst repeat/for mode in video/' init
find . | cpio -o -H newc >/lab/guard.img
