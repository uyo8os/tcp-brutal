#!/usr/bin/env bash
# Start in a fresh directory with the same toolchain as focus-build.sh.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
if [ ! -f guest/confirm.ko ]; then bash "$PLUS/bench/focus-build.sh"; fi
mkdir -p reference9 ninth packet
git -C "$PLUS" archive 14db08b brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C reference9
git -C "$PLUS" archive 7368fb7 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C ninth
sed -i 's/\r$//' ninth/{brutal*.c,brutal.h,Makefile}
for d in reference9 ninth; do (cd "$d"; make -j4); done
cp reference9/brutal.ko guest/defer.ko
cp ninth/brutal.ko guest/ninth.ko
cp "$PLUS/bench/arrival.c" "$PLUS/brutal.h" packet/
sed 's/\[8\]/[16]/g' "$PLUS/bench/observer.c" >packet/observer.c
echo 'obj-m := observer.o arrival.o' >packet/Makefile
make -C "$KERNEL_DIR" M="$PWD/packet" -j2 modules
cp packet/{arrival,observer}.ko guest/
gcc -O2 -Wall -Wextra -Werror -static -DEXPECT_VERSION=0x2000b ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/seventh/ninth/g;s/\r$//' "$PLUS/bench/churn-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn11.img)
for profile in smoke main long double; do
    inject=0
    case $profile in
        smoke) secs=6; seeds="3187"; modes="multi";;
        main) secs=40; seeds="3187 4001 4211 4481"; modes="random burst multi";;
        long) secs=60; seeds="4603 4813 4987"; modes="random burst multi";;
        double) secs=40; seeds="3187 4001 4211"; modes="random"; inject=1;;
    esac
    gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DTRACK_GAP -DTRACK_READ -DWARM_S=3 -DMEASURE_S=$secs ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
    sed "s/\r$//;s/SECONDS_HERE/$secs/g;s/INJECT_HERE/$inject/g" "$PLUS/bench/ninth-init" >guest/init
    (cd guest; find . ! -name plan | cpio -o -H newc >../common)
    for mode in $modes; do
        echo "1000 1500 $mode $seeds" >guest/plan
        (cd guest; echo plan | cpio -o -H newc >../extra)
        cat common extra >"${profile}${mode}11.img"
    done
done
