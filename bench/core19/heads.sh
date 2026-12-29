#!/bin/bash
# Run each workload in a fresh guest, one at a time.
set -euo pipefail
cd /lab
for kind in small large burst; do
    size=1048576
    algs='old new bbr'
    burst=0
    case "$kind" in
        small) size=65536 ;;
        large) algs='old new' ;;
        burst) burst=1 ;;
    esac
    mkdir -p "$kind"
    ALGS="$algs" BLOCK_BYTES="$size" DROP_BURST="$burst" bash /new/bench/core19/head.sh
    for a in $algs; do
        cp "head-1536-20-head-4-$a" "$kind/"
    done
done
