#!/usr/bin/env bash
# Run after arrival-build.sh. Never install this guest module on a host.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
cp "$PLUS/bench/arrival.c" packet/
echo 'obj-m := observer.o arrival.o' >packet/Makefile
case ${1:-double} in
    double) streak=2; name=hold11; seeds='5003 5167 5279 5437 5563 5711 5843 5987 6121 6271 6397 6521 6661 6803 6947 7103';;
    triple) streak=3; name=triple11; seeds='13577794 214713301 274135289 654746499 5916135 469352068 1247884329 622245299 515801163 794762075 1243032853 808076942 1469729852 1879725843';;
    *) exit 1;;
esac
echo "ccflags-y += -DHOLDOUT -DLOSS_STREAK=$streak" >>packet/Makefile
make -C "$KERNEL_DIR" M="$PWD/packet" -j2 modules
cp packet/arrival.ko guest/
gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DTRACK_READ -DWARM_S=3 -DMEASURE_S=60 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed -e 's/\r$//' -e 's/SECONDS_HERE/60/g;s/INJECT_HERE/1/g' \
    -e 's/for alg in \$order; do/for alg in rescue; do/' \
    -e 's/insmod \/arrival.ko/insmod \/arrival.ko split=$seed/' "$PLUS/bench/ninth-init" >guest/init
echo "1000 1500 random $seeds" >guest/plan
(cd guest; find . | cpio -o -H newc >"../$name.img")
