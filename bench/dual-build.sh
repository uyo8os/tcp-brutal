#!/usr/bin/env bash
# Fresh build directory, same toolchain as timer-build.sh.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
export KERNEL_DIR
bash "$PLUS/bench/timer-build.sh"
bash "$PLUS/bench/confirm-build.sh"
mkdir seventh
cp "$PLUS"/{brutal*.c,brutal.h,Makefile} seventh/
sed -i 's/\r$//' seventh/*
(cd seventh; make -j4)
cp seventh/brutal.ko guest/seventh.ko
gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DWARM_S=3 -DMEASURE_S=20 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/seventh-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../seventh-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 1505 2111 2233 2377 2499 2609 2719" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat seventh-common extra >"${mode}9.img"
done
# Separate eight-second blackouts to expose the next retransmission backoff.
sed -e 's/\r$//' -e 's/^            sleep 5$/            sleep 8/' "$PLUS/bench/seventh-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../seventh-deep)
for mode in ackcut datacut; do
    echo "1000 1500 $mode 1505 2111 2233" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat seventh-deep extra >"deep${mode}9.img"
done
sed 's/\r$//' "$PLUS/bench/ready-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../ready-common)
for mode in clean order native; do
    echo "1000 1500 $mode 2821 2933 3041" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat ready-common extra >"${mode}9.img"
done
gcc -O2 -Wall -Wextra -Werror -static ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/churn.c" -o guest/churn
sed 's/\r$//' "$PLUS/bench/churn-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../churn9.img)
gcc -O2 -Wall -static -DTRACK_DUAL -DTRACK_TIMER -DTRACK_REORDER -DWARM_S=3 -DMEASURE_S=60 ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/soak-init" >guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../soak-common)
for mode in random burst multi; do
    echo "1000 1500 $mode 3187 3299" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat soak-common extra >"soak${mode}9.img"
done
