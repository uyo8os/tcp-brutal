#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
if [ ! -f guest/confirm.ko ]; then
    bash "$PLUS/bench/timer-build.sh"
    bash "$PLUS/bench/confirm-build.sh"
fi
mkdir -p v7 eighth observer
git -C "$PLUS" archive 6e50888 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C v7
git -C "$PLUS" archive b4cffcb brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C eighth
sed -i 's/\r$//' eighth/{brutal*.c,brutal.h,Makefile}
for d in v7 eighth; do (cd "$d"; make -j4); done
cp v7/brutal.ko guest/seventh.ko
cp eighth/brutal.ko guest/eighth.ko
cp "$PLUS/bench/observer.c" observer/
echo 'obj-m := observer.o' >observer/Makefile
make -C "$KERNEL_DIR" M="$PWD/observer" -j2 modules
cp observer/observer.ko guest/
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000a ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/eighth/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn10.img)
for secs in 5 36 60; do
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed "s/\r$//;s/SECONDS_HERE/$secs/g" "$PLUS/bench/eighth-init" >guest/init
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    case $secs in
        5) seeds="2233"; modes="multi"; prefix=smoke;;
        36) seeds="2233 2719 3187 3299 3491"; modes="random burst multi"; prefix="";;
        60) seeds="3671 3889 4001"; modes="random burst multi"; prefix=long;;
    esac
    for mode in $modes; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"${prefix}${mode}10.img"
    done
done
