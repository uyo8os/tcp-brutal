#!/bin/bash
# Inside a disposable Debian 13 container. See README.zh.md for source mounts.
set -euo pipefail
cd /new
bash bench/core19/prepare.sh
export KERNEL_DIR=$(echo /lib/modules/*/build)
for i in 2 19; do
    (cd /v$i && make -s -j2)
    cp /v$i/brutal.ko /lab/guest/v$i.ko
done
make -s -j2
cp brutal.ko /lab/guest/new.ko
cd /lab
sed -i '/^ echo MASK/i\ if [ -e "$p/features" ]; then
/^ test .*features/a\ fi\n for k in redundancy confirm_rto window_guard sack_recovery; do if [ -e "$p/$k" ]; then echo "$k $(cat "$p/$k")"; fi; done
/^ if .*cc.*brutal.*then/c\ if [ -e "$p/features" ]; then' guest/init
cat >single <<'EOF'
#!/bin/bash
set -eu
cd /lab
line=$1; seed=$2; alg=$3; secs=$4
log=data/4096-$secs-$line-$seed-$alg
mkdir -p data
date -u; echo "$log"
sed "s/-initrd image/-initrd image-$alg/" run | bash -s "$line" "$seed" "$alg" 4096 "$secs" && grep VIDEO "$log" || { echo FAIL-$log; exit 1; }
EOF
cat >pack <<'EOF'
set -euo pipefail
cd /lab/guest
find . | grep -Ev '^\./(old|new|third|fourth|slim|v[0-9]+)\.ko$' > /tmp/list
for name; do
 { cat /tmp/list; if [ "$name" != bbr ];then test -s "$name.ko" || exit 1;echo "./$name.ko";fi; } |cpio -o -H newc > "../image-$name"
done
EOF

bash pack bbr v2 v19 new
sha256sum kernel guest/v2.ko guest/v19.ko guest/new.ko >sha256sums
for seed in 10009 10211 10427; do
    for line in normal poor; do
        for alg in v2 new v19 bbr; do echo "$line $seed $alg 60"; done
    done
done | xargs -n4 -P2 bash single
python3 /new/bench/core20/final/report.py >runs.csv
