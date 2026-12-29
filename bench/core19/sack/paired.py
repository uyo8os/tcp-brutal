"""Keep paired observations distinct from ratios between group medians."""
import csv
import re
from pathlib import Path
from statistics import median

with open("runs.csv", newline="") as f:
    rows = list(csv.DictReader(f))
assert len(rows) == 18
fields = ["Mbps", "extra95_ms", "short", "rto", "gap_ms", "stall_s", "worst_s"]
with open("paired.csv", "w", newline="") as out:
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["profile", "seed", "throughput_change_pct"] +
               [k+"_"+v for k in fields for v in ("old", "sack", "bbr")])
    for p in ["normal", "poor"]:
        ratios = []
        for seed in ["10009", "10211", "10427"]:
            r = {x["version"]: x for x in rows if x["profile"] == p and x["seed"] == seed}
            group = [r[k] for k in ("2.0.18", "2.0.19-sack", "BBR")]
            ratio = round(100*(float(group[1]["Mbps"])/float(group[0]["Mbps"])-1), 2)
            ratios.append(ratio)
            w.writerow([p, seed, ratio] + [x[k] for k in fields for x in group])
        print(p, ratios, "median change (%)", median(ratios))

with open("backoff.csv", "w", newline="") as out:
    w = csv.writer(out, lineterminator="\n")
    w.writerow(["run", "segment", "elapsed_us", "outstanding", "sacked", "lost",
                "backoff", "rto_us", "unsent"])
    for path in sorted(Path("data").glob("4096-60-*")):
        prev = None
        for line in path.read_text().splitlines():
            if not line.startswith("TAIL "):
                continue
            info = dict(re.findall(r"(\w+)=(\d+)", line))
            state = (info["seg"], info["backoff"], info["rto"])
            if state != prev and info["backoff"] != "0":
                w.writerow([path.name] + [info[k] for k in
                           ("seg", "elapsed", "outstanding", "sacked", "lost",
                            "backoff", "rto", "unsent")])
            prev = state
