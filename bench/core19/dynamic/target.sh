#!/bin/bash
set -euo pipefail
cd /lab
mkdir -p target
cp -a guest/. target/
cd target
gcc -DWARM_BYTES=2097152 -DBLOCK_BYTES=2282048 -Wall -Werror -O2 -static /new/bench/core19/head.c -o headtest
sed -i '/^echo START/,$d' init
cat >>init <<'EOF'
trap 'poweroff -f' EXIT
export EXTENDED=1
if [ "$tbline" = offline ]; then export OFFLINE=1; fi
tc qdisc replace dev right root netem limit 65536 delay 100ms rate 1000mbit
tc qdisc replace dev left root netem limit 65536 delay 100ms
$ipf netns exec r /headtest recv &
r=$!
sleep 0.25
$ipf netns exec s /headtest "$cc" &
s=$!
if [ "$tbline" = offline ]; then
    until test -e /tmp/cut; do sleep 0.01; done
    for link in right left; do tc qdisc replace dev "$link" root netem loss 100%; done
    sleep 60
    for link in right left; do tc -s qdisc show dev "$link" | head -2; done
    touch /tmp/done
    wait $s
else
    wait $s
    wait $r
fi
echo COMPLETE
poweroff -f
EOF
find . | cpio -o -H newc >../target.img
cd ..
sed 's/-initrd image/-initrd target.img/;s|f=data/|f=target-|' run >target-run
for case in "$@"; do
    mode=${case%-*}
    alg=${case#*-}
    f=target-1536-20-$mode-13-$alg
    timeout 300 bash target-run "$mode" 13 "$alg" 1536 20
    grep -E 'BEGIN|END|first_ms=|backoff=13 ' "$f"
done
