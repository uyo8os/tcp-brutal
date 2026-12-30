from pathlib import Path
from statistics import mean
import re

groups = {}
print("trial Mbps start_ms seek_first_ms seek_ms max_gap_ms idle_ms stall_ms")
for p in sorted(Path(__file__).with_name("results").glob("*.log")):
    s = p.read_text()
    alg, line, seed, rate = p.stem.split("-")
    assert "COMPLETE" in s and f"START {alg} {line} {seed} {rate}" in s
    rows = re.findall(r"^SEG (\d+) first=(\d+) gap=(\d+) idle=(\d+) total=(\d+) stall=(\d+)", s, re.M)
    ids, first, gap, idle, total, stall = zip(*(map(int, row) for row in rows))
    assert ids == tuple(range(1, 7))
    metrics = [300000000 / sum(total), total[0]/1000, first[3]/1000, total[3]/1000,
               max(gap)/1000, sum(idle)/1000, stall[-1]/1000]
    groups.setdefault((line, alg), {})[seed] = metrics
    print(p.stem, *(round(n, 2) for n in metrics))
for (line, alg), seeds in sorted(groups.items()):
    assert set(seeds) == ({"10211", "10009"} if line == "ordinary" else
                          {"10211", "10009", "13171", "15233", "16127"})
    print(line, alg, len(seeds), *(round(mean(c), 2) for c in zip(*seeds.values())))
