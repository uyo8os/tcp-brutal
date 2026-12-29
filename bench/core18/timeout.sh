#!/bin/bash
# Run after build.sh has prepared /lab/guest with prev=beta.1 and new=release.
set -euo pipefail
cd /lab
cp -a guest timeout-guest
cd timeout-guest
gcc -static -O2 -Wall -Werror /new/bench/core18/timeout.c -o tail
sed -i '/^echo START/,$d' init
echo 'if [ "$tbline" = optout ]; then export OPTOUT=1; fi' >>init
cat /new/bench/core18/timeout-init >>init
find . | cpio -o -H newc >../timeout.img
cd ..
sed 's/-initrd image/-initrd timeout.img/;s|f=data/|f=timeout-|' run >timeout-run
for case in auto-prev auto-new optout-new; do
    mode=${case%-*}
    alg=${case#*-}
    log=timeout-1536-20-$mode-5-$alg
    timeout 80 bash timeout-run "$mode" 5 "$alg" 1536 20
    grep -q 'retry=4 ' "$log"
    grep -q 'retry=5 ' "$log"
    grep 'echo_ms=' "$log"
    if [ "$case" = auto-new ]; then
        if grep -Eq 'backoff=[1-9]' "$log"; then exit 1; fi
    else
        grep -Eq 'backoff=[1-9]' "$log"
    fi
done
