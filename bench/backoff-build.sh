#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
if [ ! -f guest/confirm.ko ]; then bash "$PLUS/bench/arrival-build.sh"; fi
mkdir -p ref11 tenth packet24
git -C "$PLUS" archive 7368fb7 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C ref11
git -C "$PLUS" archive 5f062d2 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C tenth
sed -i 's/\r$//' tenth/{brutal*.c,brutal.h,Makefile}
for d in ref11 tenth; do (cd "$d"; make -j4); done
cp ref11/brutal.ko guest/ninth.ko
cp tenth/brutal.ko guest/tenth.ko
cp "$PLUS/brutal.h" packet24/
sed 's/^#define N 16/#define N 24/' "$PLUS/bench/arrival.c" >packet24/arrival.c
cp "$PLUS/bench/observer.c" packet24/observer.c
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000c ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/tenth/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn12.img)
for profile in smoke main long double triple hold2 hold3; do
    inject=0; streak=2; flags=""; split=""
    case $profile in
        smoke) secs=6; seeds="7237"; modes="multi";;
        main) secs=40; seeds="7237 7411 7621 7879"; modes="random burst multi";;
        long) secs=60; seeds="8011 8231 8363"; modes="random burst multi";;
        double|triple) secs=40; seeds="7237 7411 7621"; modes="random"; inject=1
            if [ "$profile" = triple ]; then streak=3; fi;;
        hold2|hold3) secs=60; modes="random"; inject=1; flags=-DHOLDOUT; split='split=$seed'
            if [ "$profile" = hold3 ]; then
                streak=3; seeds="13577794 214713301 274135289 654746499 5916135 469352068 1247884329 622245299 515801163 794762075 1243032853 808076942 1469729852 1879725843"
            else seeds="5003 5167 5279 5437 5563 5711 5843 5987 6121 6271 6397 6521 6661 6803 6947 7103"; fi;;
    esac
    echo 'obj-m := observer.o arrival.o' >packet24/Makefile
    echo "ccflags-y += -DOBSERVER_24 -DLOSS_STREAK=$streak $flags" >>packet24/Makefile
    make -C "$KERNEL_DIR" M="$PWD/packet24" -j2 modules
    cp packet24/{arrival,observer}.ko guest/
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DTRACK_READ -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed "s/\r$//;s/SECONDS_HERE/$secs/g;s/INJECT_HERE/$inject/g;s/STREAK_HERE/$streak/g" "$PLUS/bench/tenth-init" >guest/init
    if [ -n "$flags" ]; then
        sed -i -e 's/for alg in \$order; do/for alg in adaptive; do/' -e "s/insmod \/arrival.ko/insmod \/arrival.ko $split/" guest/init
    fi
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    for mode in $modes; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"${profile}${mode}12.img"
    done
done
