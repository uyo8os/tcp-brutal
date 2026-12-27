#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${MODULES:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
bash "$PLUS/bench/head-build.sh"
if [ ! -f guest/watch.ko ]; then
    mkdir watch
    cp "$PLUS/bench/watch.c" watch/
    echo 'obj-m := watch.o' >watch/Makefile
    make -C "$KERNEL_DIR" M="$PWD/watch" -j2 modules
    cp watch/watch.ko guest/
fi
mkdir sixth
git -C "$PLUS" archive e2e5fb51d0e8491a8d26e00ab12b4955dc6be477 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C sixth
sed -i 's/\r$//' sixth/*
(cd sixth; make -j4)
cp sixth/brutal.ko guest/sixth.ko
gcc -O2 -Wall -static -DTRACK_TIMER -DTRACK_REORDER -DWARM_S=3 -DMEASURE_S=20 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/timer-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../timer-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 1505 2111 2233 2377 2499" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat timer-common extra >"${mode}8.img"
done
for mode in ackcut datacut; do
    echo "1000 1500 $mode 1505 2111 2233" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat timer-common extra >"${mode}8.img"
done
# Separate eight-second blackouts to expose the next retransmission backoff.
sed -e 's/\r$//' -e 's/^            sleep 5$/            sleep 8/' "$PLUS/bench/timer-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../deep-common)
for mode in ackcut datacut; do
    echo "1000 1500 $mode 1505 2111 2233" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat deep-common extra >"deep${mode}8.img"
done
