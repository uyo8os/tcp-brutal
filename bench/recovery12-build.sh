#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
if [ ! -f guest/eleventh.ko ]; then bash "$PLUS/bench/urgent-build.sh"; fi
mkdir -p twelfth packet48
cp "$PLUS"/{brutal*.c,brutal.h,Makefile} twelfth/
sed -i 's/\r$//' twelfth/{brutal*.c,brutal.h,Makefile}
(cd twelfth; make -j4)
cp twelfth/brutal.ko guest/twelfth.ko
cp "$PLUS/brutal.h" packet48/
sed 's/^#define N 16/#define N 48/' "$PLUS/bench/arrival.c" >packet48/arrival.c
cp "$PLUS/bench/observer.c" packet48/observer.c
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000e ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/twelfth/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn14.img)
for profile in smoke main long cut verify double triple hold2 hold3; do
    inject=0; streak=2; flags=""; split=""
    case $profile in
        smoke) secs=8; seeds="8999"; modes="multi";;
        main) secs=60; seeds="10009 10211 9277"; modes="random burst multi";;
        verify) secs=26; seeds="10301 10457 10631 10891 11093 11213"; modes="datacut ackcut";;
        cut) secs=26; seeds="10301 10457 10631"; modes="datacut ackcut";;
        long) secs=90; seeds="10711 10903 11057"; modes="random burst multi";;
        double|triple) secs=60; seeds="10009 10211 9277"; modes="random"; inject=1
            if [ "$profile" = triple ]; then streak=3; fi;;
        hold2|hold3) secs=90; modes="random"; inject=1; flags=-DHOLDOUT; split='split=$seed'
            seeds="5003 5167 5279 5437 5563 5711 5843 5987 6121"
            if [ "$profile" = hold3 ]; then streak=3; fi;;
    esac
    echo 'obj-m := observer.o arrival.o' >packet48/Makefile
    echo "ccflags-y += -DOBSERVER_48 -DLOSS_STREAK=$streak $flags" >>packet48/Makefile
    make -C "$KERNEL_DIR" M="$PWD/packet48" -j2 modules
    cp packet48/{arrival,observer}.ko guest/
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DTRACK_READ -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed "s/\r$//;s/SECONDS_HERE/$secs/g;s/INJECT_HERE/$inject/g;s/STREAK_HERE/$streak/g" "$PLUS/bench/twelfth-init" >guest/init
    if [ "$profile" = verify ]; then
        sed -i 's/redundancy=1 audit=/redundancy=1 confirm_rto=1 audit=/' guest/init
    fi
    if [ -n "$flags" ]; then
        sed -i -e 's/for alg in \$order; do/for alg in guarded; do/' -e "s/insmod \/arrival.ko/insmod \/arrival.ko $split/" guest/init
    fi
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    for mode in $modes; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"${profile}${mode}14.img"
    done
done
