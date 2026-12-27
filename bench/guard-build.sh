#!/usr/bin/env bash
# Run after focus-build.sh, retaining its reference modules and observer.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
mkdir -p guard
git -C "$PLUS" archive 62db41c brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C guard
sed -i 's/\r$//' guard/{brutal*.c,brutal.h,Makefile}
(cd guard; make -j4)
cp guard/brutal.ko guest/guard.ko
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000a ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/guard/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../guardchurn.img)
for secs in 36 60; do
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed -e 's/\r$//' -e "s/SECONDS_HERE/$secs/g" -e 's/for alg in \$order; do/for alg in guard; do/' -e 's/focus) insmod \/eighth/guard) insmod \/guard/' "$PLUS/bench/eighth-init" >guest/init
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    case $secs in
        36) seeds="2233 2719 3187 3299 3491"; prefix="";;
        60) seeds="3671 3889 4001"; prefix=long;;
    esac
    for mode in random burst multi; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"guard${prefix}${mode}10.img"
    done
done
