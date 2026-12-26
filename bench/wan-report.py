"""Validate raw console logs and summarize paired Netem runs."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

names = dict(bbr="0", base="20002", first="20003", new="20004", off="20004")
seeds = (101, 202, 303)
profiles = ("clean", "random", "burst", "multi")
flows, copies = defaultdict(dict), {}
for f in sorted(Path(sys.argv[1]).glob("*.txt")):
    lines = f.read_text().splitlines()
    if "COMPLETE" not in lines or any(x in f.read_text() for x in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:")):
        raise ValueError(f)
    plan = next(x.split() for x in lines if x.startswith("PLAN "))
    prev = 0
    for line in lines:
        if line.startswith("START "):
            _, alg, speed, profile, seed = line.split()
            key = int(speed), int(plan[2]), profile, alg, int(seed)
            assert plan[1] == speed and seed in plan[4:] and key not in flows
            if profile == "clean":
                prev = 0
        if line.startswith("FLOW "):
            _, a, r, p, s, i, *data = line.split()
            assert (a,r,p,s) == (alg,speed,profile,seed)
            v = dict(field.split("=") for field in data)
            assert v.pop("ver") == names[a] and i not in flows[key]
            fields = {k:int(val) for k,val in v.items()}
            assert fields["samples"] > 50 and fields["rtt95"] >= fields["rtt50"] > 0
            flows[key][i] = fields
        if line.startswith("REPAIR "):
            total = int(line.split()[-1])
            assert total >= prev and (alg == "new" or total == 0)
            copies[key] = total-prev
            prev = total

def one(key):
    fs = flows[key]
    assert set(fs) == (set("1234") if key[2] == "multi" else {"1"}), key
    if key[3] in ("new", "off"):
        assert key in copies
    rates = [v["bytes"]/750000 for v in fs.values()]
    return (
        sum(rates), max(v["rtt95"] for v in fs.values()) / 1000,
        max(v["gap"] for v in fs.values()) / 1000,
        min(rates), sum(rates)**2 / (len(rates)*sum(x*x for x in rates)) if sum(rates) else 0,
        copies.get(key, 0),
    )

for rate, mtu in ((100,1500),(1000,1500),(1000,9000)):
    print(f"\n### {rate} Mbps / MTU {mtu}\n")
    print("| Profile | Algorithm | Median Mbps | Min–max Mbps | SRTT p95 ms | Longest stall ms | Slowest Mbps | Jain | Copies |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    for test in profiles:
        for a in names:
            if mtu == 9000 and a == "off":
                continue
            runs = [one((rate,mtu,test,a,seed)) for seed in seeds]
            bw, rtt, gap, low, fairness, extra = map(median,zip(*runs))
            speeds=[v[0] for v in runs]
            print(f"| {test} | {a} | {bw:.2f} | {min(speeds):.2f}–{max(speeds):.2f} | {rtt:.1f} | {gap:.1f} | {low:.2f} | {fairness:.3f} | {extra} |")
assert len(flows) == 168
assert sum(map(len, flows.values())) == 294
