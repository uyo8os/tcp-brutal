#!/bin/bash
set -euo pipefail
cd /lab
mkdir isolated
cp -r guest/. isolated/
sed '/int size = (tx ? 16 : 4) << 20;/a\    if (tx) { int cap = 256 << 10; CHECK(setsockopt(fd, IPPROTO_TCP, TCP_NOTSENT_LOWAT, \&cap, sizeof(cap))); }' flow.c >lowat.c
gcc -static -O2 -Wall -Werror -DTRACK_DUAL -DTRACK_TIMER -DWARM_S=3 -DMEASURE_S=20 lowat.c -o isolated/flow20
(cd isolated; find . | cpio -o -H newc >../iso.img)
sed 's@data/@lowat/@;s/mkdir -p data/mkdir -p lowat/;s/-initrd image/-initrd iso.img/' run >iso-run
for seed in 10009 10211 10427; do bash iso-run poor "$seed" old 448 20 & done
wait
for f in lowat/*; do grep -q COMPLETE "$f"; grep -E 'rb=|PRESSURE|sack_span' "$f" |sed 's/bins=.* rb=/rb=/'; done
test "$(grep -l COMPLETE lowat/* |wc -l)" -eq 3
