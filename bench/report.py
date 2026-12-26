"""Read raw VM console output and require one complete paired matrix per suite."""
from pathlib import Path
from statistics import median
import sys

rows = {}
scenarios = "normal high random burst loss10 loss15 loss20 train".split()
seeds = [101, 202, 303]
for path in sys.argv[1:]:
    for line in Path(path).read_text().splitlines():
        if not line.startswith("RESULT "):
            continue
        _, seed, alg, test, *data = line.split()
        fields = dict(item.split("=") for item in data)
        key = (test, alg, int(seed))
        if key in rows or fields.get("version") != {"plus": "20003", "base": "20002"}.get(alg):
            raise ValueError(line)
        mbps = int(fields["bytes"]) * 8 / 12e6
        if abs(mbps - float(fields["mbps"])) > 0.000051 or mbps <= 0:
            raise ValueError(line)
        rows[key] = mbps

if len(rows) != 72:
    raise ValueError(f"Expected 72 samples, received {len(rows)}")
print("| Scenario | BBR | v2.0.2 | v2.0.3 | vs v2.0.2 | vs BBR | Wins vs v2.0.2 |")
print("|---|---:|---:|---:|---:|---:|---:|")
for test in scenarios:
    bbr, base, plus = ([rows[test, alg, seed] for seed in seeds] for alg in ("bbr", "base", "plus"))
    b, v, p = map(median, (bbr, base, plus))
    wins = sum(a > o for a, o in zip(plus, base))
    print(f"| {test} | {b:.3f} | {v:.3f} | {p:.3f} | {p/v-1:+.2%} | {p/b-1:+.2%} | {wins}/3 |")
