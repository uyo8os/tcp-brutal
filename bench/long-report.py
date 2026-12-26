"""Compare longer runs. Refuse mixed versions, partial plans or memory pressure."""
from pathlib import Path
from statistics import median
from collections import defaultdict
import sys

MODES = ("random", "burst", "multi")
SEEDS = ("1101", "1202", "1303")
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004",
                second="20004", third="20005", fourth="20006", guard="20006")
SECONDS = 15


def check(condition, label):
    if not condition:
        raise ValueError(label)


def read(path, mode):
    text = path.read_text()
    lines = text.splitlines()
    for required in ("COMPLETE", "RACK 1", f"TIMING 3 {SECONDS}",
                     f"PLAN 1000 1500 {mode} " + " ".join(SEEDS)):
        check(lines.count(required) == 1, (path, required))
    for error in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:", "Out of memory"):
        check(error not in text, (path, error))
    flows = defaultdict(dict)
    stats = defaultdict(dict)
    active = None
    seen = set()
    for line in lines:
        if line.startswith("PRESSURE "):
            _, ns, count = line.split()
            check(ns in ("s", "r") and count == "0" and ns not in stats[active], line)
            stats[active][ns] = 0
        if not line.startswith(("FLOW ", "START ", "REPAIR ", "ARMED ")):
            continue
        kind, alg, rate, test, seed, *items = line.split()
        check(alg in VERSIONS and rate == "1000" and test == mode and seed in SEEDS, line)
        key = alg, seed
        if kind == "START":
            check(key not in seen, line)
            seen.add(key)
            active = key
            continue
        check(key == active, line)
        if kind != "FLOW":
            check(len(items) == 1 and kind not in stats[key], line)
            value = int(items[0])
            check(value >= 0 and (alg in ("second", "guard") or not value), line)
            stats[key][kind] = value
            continue
        idx = items.pop(0)
        row = dict(item.split("=") for item in items)
        check(idx not in flows[key] and row.pop("ver") == VERSIONS[alg], line)
        d = {k: int(v) for k, v in row.items()}
        check(200 <= d["samples"] <= SECONDS * 20 + 1 and d["rtt95"] >= d["rtt50"] > 0, line)
        check(0 <= d["gap"] <= SECONDS * 1000000 and 0 <= d["stall_us"] <= SECONDS * 1000000, line)
        check(d["rb"] == 131072 and d["sb"] < 67108864, line)
        flows[key][idx] = d
    results = defaultdict(list)
    for alg in VERSIONS:
        for seed in SEEDS:
            key = alg, seed
            rows = flows[key]
            check(set(rows) == (set("1234") if mode == "multi" else {"1"}), key)
            st = stats[key]
            required = {"s", "r"}
            if alg in ("off", "second", "third", "fourth", "guard"):
                required.add("REPAIR")
            if alg in ("fourth", "guard"):
                required.add("ARMED")
                check(st.get("ARMED", -1) >= st.get("REPAIR", 0), key)
            check(set(st) == required, key)
            speeds = [d["bytes"] * 8 / (SECONDS * 1e6) for d in rows.values()]

            def worst(k):
                return max(d[k] for d in rows.values()) / 1000

            def total(k):
                return sum(d[k] for d in rows.values())

            results[alg].append((sum(speeds), worst("gap"), worst("stall_us"),
                                 worst("rtt95"), min(speeds), worst("rwnd_us"),
                                 total("dsack"), total("rto"), st.get("REPAIR", 0),
                                 st.get("ARMED", 0)))
    return results


def report(root):
    print("# 1000 Mbps, 200 ms RTT, MTU 1500, 3 s warm-up, 15 s measurement")
    print("\nEach row gives medians over three seeds. Copies and candidates include warm-up.")
    for mode in MODES:
        results = read(root / (mode + "6.txt"), mode)
        print(f"\n## {mode}\n")
        print("| CC | Mbps | Range | Max gap ms | Stalled ms | SRTT p95 ms | Slowest Mbps | RWND limited ms | DSACK | RTO | Copies | v4 candidates |")
        print("|---|" + "---:|" * 11)
        for alg, runs in results.items():
            speeds = [r[0] for r in runs]
            speed, *others = map(median, zip(*runs))
            print(f"| {alg} | {speed:.2f} | {min(speeds):.2f}–{max(speeds):.2f} | "
                  + " | ".join(f"{v:.2f}" for v in others) + " |")
        print("\n| Pair | Faster | Shorter max gap | Less stalled time | Fewer DSACKs |")
        print("|---|---:|---:|---:|---:|")
        for a, b in (("fourth", "off"), ("fourth", "third"), ("guard", "second"),
                     ("guard", "off"), ("guard", "fourth")):
            wins = [sum(x[i] > y[i] if i == 0 else x[i] < y[i]
                        for x, y in zip(results[a], results[b])) for i in (0, 1, 2, 6)]
            print(f"| {a} vs {b} | " + " | ".join(f"{w}/3" for w in wins) + " |")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
