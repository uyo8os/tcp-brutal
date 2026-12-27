#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${MODULES:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
bash "$PLUS/bench/long-build.sh"
mkdir fifth
git -C "$PLUS" archive 03c9c345cefdcb8e8574d0fb7d1c485ca9033afd brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C fifth
sed -i 's/\r$//' fifth/*
(cd fifth; make -j4)
cp fifth/brutal.ko guest/fifth.ko
gcc -O2 -Wall -static -DTRACK_REORDER -DWARM_S=3 -DMEASURE_S=20 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/head-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../head-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 1404 1505 1606" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat head-common extra >"${mode}7.img"
done
sed 's/\r$//' "$PLUS/bench/small-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../small-common)
for mode in burst random; do
    echo "1000 1500 $mode 1404 1505 1606" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat small-common extra >"small${mode}7.img"
done
