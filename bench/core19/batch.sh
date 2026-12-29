#!/bin/bash
set -euo pipefail
cd /lab
if [ "$#" -eq 0 ]; then set -- old new bbr; fi
failed=0
order=("$@")
for seed in 10009 10211 10427; do
    for line in normal poor; do
        for alg in "${order[@]}"; do
            f=data/4096-60-$line-$seed-$alg
            test ! -e "$f" || { grep -q COMPLETE "$f"; continue; }
            date -u
            echo "$f"
            bash run "$line" "$seed" "$alg" 4096 60 || { echo "FAILED $f"; failed=1; continue; }
            grep 'VIDEO ' "$f"
        done
    done
    order=("${order[@]:1}" "${order[0]}")
done
exit "$failed"
