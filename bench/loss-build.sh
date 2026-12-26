#!/usr/bin/env bash
# Supply the same build variables as wan-build.sh, use a fresh directory.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}" "${MODULES:?}"
export KERNEL_DIR
bash "$PLUS/bench/wan-build.sh"
mv guest/new.ko guest/second.ko
mkdir shadow third
cp new/{brutal*.c,brutal.h,Makefile} shadow/
python3 "$PLUS/bench/shadow.py" shadow
git -C "$PLUS" archive dfbf498ec515fe5e2a25ba71af86892f646693e4 brutal.h brutal_cc.c brutal_rules.c brutal_sockopt.c brutal_repair.c Makefile | tar -x -C third
sed -i 's/\r$//' third/*
for impl in shadow third; do
    (cd "$impl"; make -j4)
    cp "$impl/brutal.ko" "guest/$impl.ko"
done
gcc -O2 -Wall -static ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/loss.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/loss-init" >guest/init
chmod +x guest/init
(cd guest; find . ! -name plan | cpio -o -H newc >../loss-common)
image() {
    echo "1000 1500 $2" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat loss-common extra >"$1.img"
}
image main5 "random 101 202 303 404 505 606"
image shadow5 "shadow 101 202 303 404 505 606"
for mode in clean burst multi diag; do image "${mode}5" "$mode 101 202 303"; done
image auto5 "autotune 101 202 303"
image rack5 "rack 101 202 303 404 505 606"
image ctl5 "controlled 707 808 909"
image fair5 "fair 707 808 909"
