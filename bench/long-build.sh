#!/usr/bin/env bash
set -euo pipefail
: "${PLUS:?}" "${MODULES:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
bash "$PLUS/bench/loss-build.sh"
mkdir fourth
git -C "$PLUS" archive cae1bb56e41c8a5a9b7ccbe3c00829b26bd8d695 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C fourth
sed -i 's/\r$//' fourth/*
(cd fourth; make -j4)
cp fourth/brutal.ko guest/fourth.ko
gcc -O2 -Wall -static -DWARM_S=3 -DMEASURE_S=15 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/long-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../long-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 1101 1202 1303" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat long-common extra >"${mode}6.img"
done
