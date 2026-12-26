#!/usr/bin/env bash
# Run in a fresh build directory with PLUS pointing at the fork.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}" "${MODULES:?}"
export KERNEL_DIR
mkdir guest base first new
mkdir -p guest/{bin,lib64,dev,proc,sys,tmp,run}
git -C "$PLUS" archive 926915970780324448f7d37f502be2fba20e89f3 | tar -x -C base
git -C "$PLUS" archive 42dfda19756b52a224a0c9f2a5dc001ff62a5a16 | tar -x -C first
git -C "$PLUS" archive 8eba291fea7f6a7dca25ac07228cd54970f68f84 | tar -x -C new
for impl in base first new; do
    (cd "$impl"; make -j4)
    cp "$impl/brutal.ko" "guest/$impl.ko"
done
gcc -O2 -Wall -static ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/wan.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/wan-init" >guest/init
chmod +x guest/init
cp "$(command -v busybox)" guest/bin/
ln -s busybox guest/bin/sh
for x in ip tc ethtool; do
    cp "$(command -v "$x")" "guest/bin/$x-full"
    for f in $(ldd "$(command -v "$x")" | grep -oE '/[^ ]+\.so[^ ]*'); do cp -L "$f" guest/lib64; done
done
ln -s lib64 guest/lib
for x in tcp_bbr veth sch_netem; do
    zstd -dc "$(find "$MODULES" -name "$x.ko.zst" -print -quit)" >"guest/$x.ko"
done
(cd guest; find . | cpio -o -H newc >../common)
image() {
    echo "$2" >guest/plan
    (cd guest; echo plan | cpio -o -H newc >../extra)
    cat common extra >"$1.img"
}
image f100 "100 1500 old 101 202 303"
image fixed "1000 1500 baseline 101"
image f1000 "1000 1500 old 202 303"
image fjum "1000 9000 old 101 202 303"
for speed in 100 1000; do
    image rep$speed "$speed 1500 next 101 202 303"
    image off$speed "$speed 1500 ablation 101 202 303"
done
image repjum "1000 9000 next 101 202 303"
image paired "1000 1500 paired 404 505 606 707 808 909"
