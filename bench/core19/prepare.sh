#!/bin/bash
# Fresh Debian 13 container, /old=v2.0.18, /new=working tree (LF).
set -euo pipefail
cd /new
# Share core18's namespace topology, telemetry, and static binaries.
sed -e '/^find .*cpio/q' -e 's/^versions=(old new)/versions=(old)/' \
    -e 's/^tail_run=0/tail_run=1/' -e '/^sha256sum guest/d' \
    -e '/^mv loss.c/i sed -i "s/(tx ? 16 : 4) << 20/64 << 20/;s/((tx ? 32 : 8) << 20)/(128 << 20)/;s/12500000, 20/125000000, 20/" loss.c vod.c' \
    -e '/^cp init guest/i sed -i "s/limit 3000/limit 65536/g;s/rate 100mbit/rate 1000mbit/;s/ 2 100 / 2 1000 /g" init' \
    bench/core18/build.sh | COMPARE18=0 bash
cd /lab
grep '125000000, 20' vod.c
grep -F '125000ULL * atoi(argv[3])' flow.c
test "$(grep -c ' 2 1000 ' guest/init)" = 2
grep 'rate 1000mbit' guest/init
sed -i 's/timeout 520/timeout 720/' run
sha256sum guest/old.ko kernel
