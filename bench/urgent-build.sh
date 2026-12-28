#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
if [ ! -f guest/tenth.ko ]; then bash "$PLUS/bench/backoff-build.sh"; fi
mkdir -p eleventh packet32
git -C "$PLUS" archive 298dde8 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C eleventh
sed -i 's/\r$//' eleventh/{brutal*.c,brutal.h,Makefile}
(cd eleventh; make -j4)
cp eleventh/brutal.ko guest/eleventh.ko
cp "$PLUS/brutal.h" packet32/
sed 's/^#define N 16/#define N 32/' "$PLUS/bench/arrival.c" >packet32/arrival.c
cp "$PLUS/bench/observer.c" packet32/observer.c
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000d ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/eleventh/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn13.img)
for profile in smoke main long extra double triple hold2 hold3; do
    inject=0; streak=2; flags=""; split=""
    case $profile in
        smoke) secs=8; seeds="8999"; modes="multi";;
        main) secs=60; seeds="9001 9137 9277"; modes="random burst multi";;
        extra) secs=90; seeds="9767 9871 9949"; modes="random";;
        long) secs=90; seeds="9413 9539"; modes="random burst multi";;
        double|triple) secs=60; seeds="9001 9137 9277"; modes="random"; inject=1
            if [ "$profile" = triple ]; then streak=3; fi;;
        hold2|hold3) secs=90; modes="random"; inject=1; flags=-DHOLDOUT; split='split=$seed'
            seeds="5003 5167 5279 5437 5563 5711"
            if [ "$profile" = hold3 ]; then streak=3; fi;;
    esac
    echo 'obj-m := observer.o arrival.o' >packet32/Makefile
    echo "ccflags-y += -DOBSERVER_32 -DLOSS_STREAK=$streak $flags" >>packet32/Makefile
    make -C "$KERNEL_DIR" M="$PWD/packet32" -j2 modules
    cp packet32/{arrival,observer}.ko guest/
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DTRACK_READ -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed "s/\r$//;s/SECONDS_HERE/$secs/g;s/INJECT_HERE/$inject/g;s/STREAK_HERE/$streak/g" "$PLUS/bench/eleventh-init" >guest/init
    if [ -n "$flags" ]; then
        sed -i -e 's/for alg in \$order; do/for alg in urgent; do/' -e "s/insmod \/arrival.ko/insmod \/arrival.ko $split/" guest/init
    fi
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    for mode in $modes; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"${profile}${mode}13.img"
    done
done
