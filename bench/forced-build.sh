#!/usr/bin/env bash
# Run after guard-build.sh. Only v7 and v8 have the verified replaying layout.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
mkdir -p forced
cp "$PLUS/bench/forced.c" "$PLUS/brutal.h" forced/
echo 'obj-m := forced.o' >forced/Makefile
make -C "$KERNEL_DIR" M="$PWD/forced" -j2 modules
cp forced/forced.ko guest/
gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DWARM_S=3 -DMEASURE_S=36 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed -e 's/\r$//' -e 's/SECONDS_HERE/36/g' \
    -e 's/for alg in \$order; do/case $seed in 2233) order="dual focus guard";; 2719) order="guard dual focus";; 3187) order="focus guard dual";; esac\n    for alg in $order; do/' \
    -e '/focus) insmod/i\            guard) insmod /guard.ko redundancy=1;;' \
    -e '/insmod \/observer.ko/a\        insmod /forced.ko' \
    -e '/rmmod observer/i\        echo INJECT $(cat /sys/module/forced/parameters/results)\n        rmmod forced' \
    "$PLUS/bench/eighth-init" >guest/init
echo "1000 1500 random 2233 2719 3187" >guest/plan
(cd guest; find . | cpio -o -H newc >../inject10.img)
