#!/usr/bin/env bash
# Run after timer-build.sh in the same directory.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
mkdir confirm
git -C "$PLUS" archive 993948180a553cb4b3f42b9a16121fd680db0e93 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C confirm
sed -i 's/\r$//' confirm/*
(cd confirm; make -j4)
cp confirm/brutal.ko guest/confirm.ko
gcc -O2 -Wall -static -DTRACK_TIMER -DTRACK_REORDER -DWARM_S=3 -DMEASURE_S=20 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/confirm-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../confirm-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 1505 2111 2233 2377 2499" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat confirm-common extra >"${mode}8d.img"
done
# Separate eight-second blackouts to expose the next retransmission backoff.
sed -e 's/\r$//' -e 's/^            sleep 5$/            sleep 8/' "$PLUS/bench/confirm-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../confirm-deep)
for mode in ackcut datacut; do
    echo "1000 1500 $mode 1505 2111 2233" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat confirm-deep extra >"deep${mode}8d.img"
done
