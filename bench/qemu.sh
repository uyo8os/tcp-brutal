#!/bin/bash
set -euo pipefail
: "${BASE:?}" "${PLUS:?}" "${KERNEL_DIR:?}" "${MODULES:?}" "${IMAGE:?}"
[ ! -e guest ] || { echo "Use a fresh build directory" >&2; exit 1; }
# Run inside a clean build directory. Supply BASE, PLUS, KERNEL_DIR and IMAGE.
mkdir -p guest/{bin,lib64,dev,proc,sys,tmp,run} plus
cp "$PLUS"/{brutal*.c,brutal.h,Makefile} plus/
sed -i 's/\r$//' plus/*
(cd plus; make -j4)
cp plus/brutal.ko guest/plus.ko
cp "$BASE"/brutal.ko guest/base.ko
gcc -DTARGET_BPS="${TARGET_BPS:-1000000}" -O2 -Wall -static ${SYSROOT:+--sysroot="$SYSROOT"} "$PLUS/bench/flow.c" -o guest/flow
sed 's/\r$//' "$PLUS/bench/init" >guest/init
chmod +x guest/init
if [[ ${1:-} == stress ]]; then touch guest/stress; fi
cp "$(which busybox)" guest/bin/
ln -sfn busybox guest/bin/sh
for x in ip tc ethtool; do
    cp "$(which $x)" "guest/bin/$x-full"
    for f in $(ldd "$(which $x)" | grep -oE '/[^ ]+\.so[^ ]*'); do cp -L "$f" guest/lib64; done
done
ln -sfn lib64 guest/lib
for x in tcp_bbr veth sch_netem; do
    zstd -dc "$(find "$MODULES" -name "$x.ko.zst" -print -quit)" >guest/$x.ko
done
(cd guest; find . | cpio -o -H newc >../initrd)
qemu-system-x86_64 ${ROMDIR:+-L "$ROMDIR"} -accel tcg -cpu max -m 768 -smp 2 -nographic -nodefaults -serial stdio -no-reboot ${BIOS:+-bios "$BIOS"} -kernel "$IMAGE" -initrd initrd -append "console=ttyS0 panic=1 quiet nokaslr" | tee guest-console.txt
grep -q "^COMPLETE" guest-console.txt
