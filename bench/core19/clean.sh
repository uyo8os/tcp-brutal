#!/bin/bash
# Zero-loss calibration on the same emulated CPU, RTT, and gigabit link.
set -euo pipefail
cd /lab
mkdir -p calibration
cp -a guest/. calibration/
cd calibration
sed -i "s/loss='random 1%'/loss='random 0%'/" init
find . | cpio -o -H newc >../calibration.img
cd ..
sed 's/-initrd image/-initrd calibration.img/;s|f=data/|f=clean-|' run >calibration-run
for alg in old new bbr; do
    bash calibration-run normal 10009 "$alg" 4096 20
    grep -E 'qdisc netem|dropped|sack_span=' "clean-4096-20-normal-10009-$alg"
done
