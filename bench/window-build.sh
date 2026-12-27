#!/usr/bin/env bash
# Run after defer-build.sh, in a separate diagnostic image only.
set -euo pipefail
: "${PLUS:?}" "${KERNEL_DIR:?}"
cp "$PLUS/bench/forced.c" forced/
echo 'ccflags-y += -DMEASURE_RETRY' >forced/Makefile
echo 'obj-m := forced.o' >>forced/Makefile
make -C "$KERNEL_DIR" M="$PWD/forced" -j2 modules
cp forced/forced.ko guest/
# The previous build left the 36 s forced loss profile in guest/.
grep -q 'for alg in defer' guest/init
grep -q 'TIMING 3 36' guest/init
grep -q '1000 1500 random 2233 2719 3187$' guest/plan
sed -i '/echo INJECT/a\        cat /sys/module/forced/parameters/timing' guest/init
(cd guest; find . | cpio -o -H newc >../window10.img)
