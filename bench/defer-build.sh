#!/usr/bin/env bash
# Run after forced-build.sh, retaining its reference modules and observer.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
mkdir -p defer
cp "$PLUS"/{brutal*.c,brutal.h,Makefile} defer/
sed -i 's/\r$//' defer/{brutal*.c,brutal.h,Makefile}
(cd defer; make -j4)
cp defer/brutal.ko guest/defer.ko
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000a ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/defer/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../deferchurn.img)
for secs in 36 60; do
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed -e 's/\r$//' -e "s/SECONDS_HERE/$secs/g" -e 's/for alg in \$order; do/for alg in defer; do/' -e 's/focus) insmod \/eighth/defer) insmod \/defer/' "$PLUS/bench/eighth-init" >guest/init
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    case $secs in
        36) seeds="2233 2719 3187 3299 3491"; prefix="";;
        60) seeds="3671 3889 4001"; prefix=long;;
    esac
    for mode in random burst multi; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"defer${prefix}${mode}10.img"
    done
done
# Same controlled loss injection as forced-build.sh, final variant only.
gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DWARM_S=3 -DMEASURE_S=36 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed -e 's/\r$//' -e 's/SECONDS_HERE/36/g' \
    -e 's/for alg in \$order; do/for alg in defer; do/' \
    -e 's/focus) insmod \/eighth/defer) insmod \/defer/' \
    -e '/insmod \/observer.ko/a\        insmod /forced.ko' \
    -e '/rmmod observer/i\        echo INJECT $(cat /sys/module/forced/parameters/results)\n        rmmod forced' \
    "$PLUS/bench/eighth-init" >guest/init
echo "1000 1500 random 2233 2719 3187" >guest/plan
(cd guest; find . | cpio -o -H newc >../deferinject10.img)
