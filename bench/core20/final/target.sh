#!/bin/bash
set -euo pipefail
cd /lab
warm=${1:-262144}
case "$warm" in
  262144|2097152) ;;
  *) exit 2 ;;
esac
mkdir -p "loss-$warm"
cd "loss-$warm"
ln -sfn ../guest guest
ln -sfn ../kernel kernel
sed 's|^cd /lab$|cd /lab/loss-'"$warm"'|' ../run >run
mkdir -p target
cp -a guest/. target/
cd target
# Recreate the 218-packet flight with three leading losses.
sed -e 's/? 18 \* mss/? 3 * mss/' -e 's/info.tcpi_sacked + 18/info.tcpi_sacked + 3/' \
    -e 's/(offline ? 1 : 13)/(offline ? 1 : 14)/' \
    -e 's/while (access("\/tmp\/reopen", F_OK)) usleep(1000);/if (getenv("FIXED")) usleep(18000000); else while (access("\/tmp\/reopen", F_OK)) usleep(1000);/' \
    -e 's/sizeof(data) >= WARM/sizeof(data) >= 65536/' \
    -e 's/CHECK(reopened);/CHECK(reopened || getenv("FIXED"));/' \
    /new/bench/core19/head.c >../head218.c
# Model a peer still sending small upstream messages while the head
# is lost. These reverse bytes belong to the guest test only.
python3 - <<'PY'
from pathlib import Path
f = Path("../head218.c")
s = f.read_text()
s = s.replace('    if (getenv("FIXED"))', '''    if (getenv("FEEDBACK")) {
        long long next = start + 250;
        while (access("/tmp/reopen", F_OK)) {
            if (now_ms() >= next) {
                CHECK(write(s, "f", 1) == 1);
                next = now_ms() + 250;
            }
            usleep(1000);
        }
    } else if (getenv("FIXED"))''')
s = s.replace('    while (!poll(&p, 1, 20)) {', '''    unsigned feedback = 0;
    while (1) {
        int rc = poll(&p, 1, 20);
        CHECK(rc >= 0);
        if (rc) {
            CHECK(recv(s, &reply, 1, MSG_PEEK) == 1);
            if (reply != 'f') break;
            CHECK(read(s, &reply, 1) == 1);
            ++feedback;
        }''')
s = s.replace('    CHECK(reopened ||', '''    if (getenv("FEEDBACK")) CHECK(feedback > 0);
    CHECK(reopened ||''')
f.write_text(s)
PY
gcc -DWARM_BYTES="$warm" -DBLOCK_BYTES=315664 -Wall -Werror -O2 -static ../head218.c -o headtest
sed -i '/^echo START/,$d' init
cat >>init <<'EOF'
trap 'poweroff -f' EXIT
export EXTENDED=1
if [ "$tbline" = feedback ]; then export FEEDBACK=1; fi
if [ "$tbline" = fixed ]; then export FIXED=1; fi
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
for case in feedback-new feedback-v19 offline-new offline-v19; do
    mode=${case%-*}
    alg=${case#*-}
    f=target-1536-20-$mode-14-$alg
    timeout 300 bash target-run "$mode" 14 "$alg" 1536 20
    grep -E 'BEGIN|END|first_ms=|backoff=14 ' "$f"
done
python3 /new/bench/core20/final/target.py
