#!/bin/bash
set -euo pipefail
cd /lab
mkdir -p head-guest
cp -a guest/. head-guest/
cd head-guest
gcc -DBLOCK_BYTES=${BLOCK_BYTES:-65536} -Wall -Werror -O2 -static /new/bench/core19/head.c -o headtest
sed -i '/^echo START/,$d' init
if [ "${DROP_BURST:-0}" = 1 ]; then echo 'export DROP_BURST=1' >>init; fi
cat >>init <<'EOF'
trap 'poweroff -f' EXIT
tc qdisc replace dev right root netem delay 50ms rate 1000mbit
tc qdisc replace dev left root netem delay 50ms
$ipf netns exec r /headtest recv &
a=$!
sleep 0.25
$ipf netns exec s /headtest "$cc"
wait $a
echo COMPLETE
poweroff -f
EOF
find . | cpio -o -H newc >../head.img
cd ..
sed 's/-initrd image/-initrd head.img/;s|f=data/|f=head-|' run >head-run
for alg in ${ALGS:-old new bbr}; do
    timeout 90 bash head-run head 4 "$alg" 1536 20
    grep -q 'first_ms=' head-1536-20-head-4-"$alg"
    tail -10 head-1536-20-head-4-"$alg"
done
