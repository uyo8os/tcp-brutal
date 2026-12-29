#!/bin/bash
# Produce a separate recovery-only module for paired download controls.
set -euo pipefail
cd /lab
mkdir -p only
cp /old/{Makefile,brutal_cc.c,brutal_repair.c,brutal_sockopt.c,brutal_rules.c} only/
cp /new/brutal.h only/
python3 - <<'PY'
from pathlib import Path
new = Path('/new/brutal_cc.c').read_text()
p = Path('only/brutal_cc.c')
old = p.read_text()
p.write_text(old[:old.index('static void brutal_init')] +
             new[new.index('static void brutal_init'):new.index('static void brutal_release')] +
             old[old.index('static void brutal_release'):])
PY
(cd only; make -s -j2 KERNEL_DIR="$(echo /lib/modules/*/build)")
cp -a guest isolated
cp only/brutal.ko isolated/only.ko
cd isolated
find . | cpio -o -H newc >../isolated.img
cd ..
sed 's/-initrd image/-initrd isolated.img/;s|f=data/|f=controls/|' run >control-run
mkdir -p controls
for arg in "normal 10211 old only new" "poor 10211 new only old" "poor 10009 only old new"; do
    read -r line seed order <<<"$arg"
    for alg in $order; do
        bash control-run "$line" "$seed" "$alg" 4096 20
    done
done
python3 /new/bench/core19/controls.py
