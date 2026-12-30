#!/bin/bash
set -euo pipefail
cd /fast/bench/video21
sed -i 's/\r$//' build.sh init activity.patch
ln -sfn /fast/bench/video21 /bench
bash build.sh v21 fast seek
cd /lab/guest
gcc -Wall -Werror -O2 -static /test/seek.c -o vod
sha256sum *.ko | grep -E ' (v21|fast|seek)\.ko'
find . | cpio -o -H newc >/lab/final.img
