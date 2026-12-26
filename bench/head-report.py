"""Compare longer runs. Refuse mixed versions, partial plans or memory pressure."""
from pathlib import Path
from statistics import median
from collections import defaultdict
import sys

MODES = ("random", "burst", "multi")
SEEDS = ("1404", "1505", "1606")
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004",
                third="20005", fourth="20006", guard="20006",
                fifth="20007", rescue="20007")
SECONDS = 20


def check(condition, label):
    if not condition:
        raise ValueError(label)


def read(path, mode, small=False):
    versions = {k: VERSIONS[k] for k in ("off", "fifth", "rescue")} if small else VERSIONS
    text = path.read_text()
    lines = text.splitlines()
    for required in ("COMPLETE", "RACK 1", f"TIMING 3 {SECONDS}",
                     f"PLAN 1000 1500 {mode} " + " ".join(SEEDS)):
        check(lines.count(required) == 1, (path, required))
    for error in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:", "Out of memory"):
        check(error not in text, (path, error))
    if mode == "burst":
        loss = "gemodel p 5% r 30%" if small else "gemodel p 1% r 9%"
    else:
        loss = "loss 12%" if small else "loss 5%"
    check(text.count(loss) == len(versions) * len(SEEDS), (path, loss))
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
        check(alg in versions and rate == "1000" and test == mode and seed in SEEDS, line)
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
            check(value >= 0 and (alg in ("guard", "rescue") or not value), line)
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
    for alg in versions:
        for seed in SEEDS:
            key = alg, seed
            rows = flows[key]
            check(set(rows) == (set("1234") if mode == "multi" else {"1"}), key)
            st = stats[key]
            required = {"s", "r"}
            if alg in ("off", "third", "fourth", "guard", "fifth", "rescue"):
                required.add("REPAIR")
            if alg in ("fourth", "guard", "fifth", "rescue"):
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
                                 st.get("ARMED", 0), total("reord")))
    return results


def watch(root, probe=False):
    prefix = "probe" if probe else "watch"
    seeds = ("1404", "1505", "1606", "1909") if probe else ("1707", "1808")
    controllers = ("rescue",) if probe else ("off", "guard", "fifth", "rescue")
    expected = {(a, s) for a in controllers for s in seeds}
    print("\n## Small window diagnostics, " + prefix + "\n")
    print("| Mode | Seed | CC | Samples | Peak RACK steps | Samples above 1 | Increases | Copies | DSACK |")
    print("|---|---:|---|---:|---:|---:|---:|---:|---:|")
    for mode in ("random", "burst"):
        path = root / (prefix + mode + "7.txt")
        text = path.read_text()
        check("COMPLETE" in text and "RACK 1" in text and "TIMING 3 20" in text, path)
        check(f"PLAN 1000 1500 {mode} " + " ".join(seeds) in text, path)
        check(not any(x in text for x in ("BUG:", "WARNING:", "panic", "Oops:", "Call Trace:")), path)
        check(text.count("PRESSURE s 0\n") == text.count("PRESSURE r 0\n") == len(expected), path)
        copies, feedback, observed = {}, {}, set()
        for line in text.splitlines():
            if line.startswith(("FLOW ", "REPAIR ")):
                kind, cc, rate, test, seed, value, *items = line.split()
                key = cc, seed
                check(key in expected and rate == "1000" and mode == test, line)
                if kind == "FLOW":
                    d = dict(item.split("=") for item in items)
                    check(key not in feedback and value == "1" and d["ver"] == VERSIONS[cc], line)
                    check(int(d["samples"]) >= 200, line)
                    feedback[key] = int(d["dsack"])
                else:
                    check(key not in copies and (cc in ("guard", "rescue") or value == "0"), line)
                    copies[key] = int(value)
            elif line.startswith("WATCH "):
                _, cc, seed, *fields = line.split()
                n, peak, raised, rises = map(int, fields)
                key = cc, seed
                check(key in expected and key not in observed and n > 0 and peak >= 1, line)
                check(0 <= rises <= raised <= n and (peak > 1) == bool(raised), line)
                observed.add(key)
                print(f"| {mode} | {seed} | {cc} | {n} | {peak} | {raised} | {rises} | {copies[key]} | {feedback[key]} |")
        check(observed == expected, path)


def report(root):
    print("# 1000 Mbps, 200 ms RTT, MTU 1500, 3 s warm-up, 20 s measurement")
    print("\nEach row gives medians over three seeds. Copies and candidates include warm-up.")
    for label in (*MODES, "smallrandom", "smallburst"):
        small = label.startswith("small")
        mode = label[5:] if small else label
        results = read(root / (label + "7.txt"), mode, small)
        print(f"\n## {label}\n")
        print("| CC | Mbps | Range | Max gap ms | Stalled ms | SRTT p95 ms | Slowest Mbps | RWND limited ms | DSACK | RTO | Copies | Candidates | Reordering events |")
        print("|---|" + "---:|" * 12)
        for alg, runs in results.items():
            speeds = [r[0] for r in runs]
            speed, *others = map(median, zip(*runs))
            print(f"| {alg} | {speed:.2f} | {min(speeds):.2f}–{max(speeds):.2f} | "
                  + " | ".join(f"{v:.2f}" for v in others) + " |")
        print("\n| Pair | Faster | Shorter max gap | Less stalled time | Fewer DSACKs | Less RWND limited time | Joint speed and gap wins |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        for a, b in (("rescue", "off"), ("rescue", "fifth"), ("rescue", "guard"),
                     ("fifth", "off"), ("rescue", "fourth")):
            if a not in results or b not in results:
                continue
            wins = [sum(x[i] > y[i] if i == 0 else x[i] < y[i]
                        for x, y in zip(results[a], results[b])) for i in (0, 1, 2, 6, 5)]
            wins.append(sum(x[0] > y[0] and x[1] < y[1] for x, y in zip(results[a], results[b])))
            print(f"| {a} vs {b} | " + " | ".join(f"{w}/3" for w in wins) + " |")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
    watch(Path(sys.argv[1]))
    watch(Path(sys.argv[1]), probe=True)
