#!/bin/bash
set -euo pipefail
cd /new
make -s -j2 KERNEL_DIR="$(echo /lib/modules/*/build)"
cp brutal.ko /lab/guest/new.ko
cd /lab/guest
sha256sum new.ko
find . | cpio -o -H newc >/lab/candidate.img
mv /lab/candidate.img /lab/image
