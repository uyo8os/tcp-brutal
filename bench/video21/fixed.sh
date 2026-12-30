#!/bin/bash
set -euo pipefail
cd /lab/guest
mkdir -p /lab/src/bench/core19
tr -d '\r' </v21/bench/core19/head.c >/lab/src/bench/core19/head.c
tr -d '\r' </v21/bench/core21/build.sh | sed -n '/^sed -e .*unsigned width/,/^gcc .*headtest/p' | sed 's@/new/@/lab/src/@g;s/width = 3 /width = 10 /;s/199824/741376/' >../build-fixed
bash -e ../build-fixed
sed '/^cc=brutal/,$d' /v21/bench/core18/init >init
cat >>init <<'EOF'
insmod /$alg.ko
echo MODULE $(sha256sum /$alg.ko)
for link in left right;do /bin/tc-full qdisc replace dev $link root netem delay 100ms; done
for TAIL in 1550 2250 3200 4500;do
 export TAIL
 echo CASE $alg $TAIL
 $ipf netns exec r /headtest recv &
 r=$!
 sleep .2
 $ipf netns exec s /headtest brutal
 wait $r
done
echo COMPLETE
poweroff -f
EOF
find .|cpio -o -H newc >/lab/fixed
