#!/bin/bash
set -euo pipefail
cd /new/bench/core19
bash prepare.sh
(cd /prev; make -s -j2 KERNEL_DIR="$(echo /lib/modules/*/build)")
cp /prev/brutal.ko /lab/guest/prev.ko
bash candidate.sh
cd /lab
sha256sum guest/{old,prev,new}.ko image kernel >SHA256SUMS
cat SHA256SUMS
bash /new/bench/core19/dynamic/target.sh replay-new offline-new offline-prev replay-prev
bash /new/bench/core19/batch.sh prev new old bbr
sed 's/for alg in old new bbr/for alg in old prev new bbr/' /new/bench/core19/clean.sh | bash
bash /new/bench/core18/edge.sh
python3 /new/bench/core19/dynamic/report.py
python3 /new/bench/core19/dynamic/verify.py
