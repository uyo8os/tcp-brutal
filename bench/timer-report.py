"""Validate timer trials and report both paired wins and absolute medians."""
import csv
from pathlib import Path
from statistics import median
import sys

SEEDS = "1505 2111 2233 2377 2499".split()
MAIN = ("random", "burst", "multi")
CUT = ("ackcut", "datacut", "deepackcut", "deepdatacut")
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004", third="20005",
                fourth="20006", fifth="20007", sixth="20008", timer="20008")
FIELDS = ("Mbps", "gap_ms", "stall_ms", "rwnd_ms", "slowest_Mbps", "ack_ms", "frozen_ms",
          "rto", "dsack", "rack_peak", "rack_rises", "armed", "stalls", "probes",
          "copies", "RTO_copies", "srtt95_ms", "max_backoff")


def check(ok, label):
    if not ok:
        raise ValueError(label)


def read(path, profile, confirm=False):
    text = path.read_text()
    lines = text.splitlines()
    cut = profile in CUT
    mode = profile[4:] if profile.startswith("deep") else profile
    duration = 8000 if profile.startswith("deep") else 5000
    dev = "left" if mode == "ackcut" else "right"
    seeds = SEEDS[:3] if cut else SEEDS
    ccs = ("off", "sixth", "timer") if cut else tuple(VERSIONS)
    if confirm:
        ccs = ("timer", "confirm") if cut else ("off", "confirm")
    for token in ("COMPLETE", "RACK 1", "TIMING 3 20", f"PLAN 1000 1500 {mode} " + " ".join(seeds)):
        check(lines.count(token) == 1, (path, token))
    for error in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:", "Out of memory", "RTNETLINK"):
        check(error not in text, (path, error))
    tests = {}
    key = None
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        kind = parts[0]
        if kind == "START":
            _, cc, rate, test, seed = parts
            key = (cc, seed)
            check(rate == "1000" and test == mode and cc in ccs and seed in seeds and key not in tests, line)
            tests[key] = trial = {"flows": {}}
        elif key is None:
            continue
        elif kind in ("CUT", "RESTORE"):
            check(cut and parts[1] == dev and kind not in trial, line)
            trial[kind] = int(parts[2])
        elif kind == "qdisc":
            check("netem" in line and "delay 100ms" in line and "rate 1Gbit" in line, line)
            if cut and "loss 100%" in line:
                check("CUT" in trial and "RESTORE" not in trial, line)
                trial["blackout"] = True
            else:
                loss = "gemodel p 1% r 9%" if mode == "burst" else "loss 5%"
                check(cut or (loss in line and "seed " + seed in line), line)
                trial["qdisc"] = True
        elif kind == "PRESSURE":
            check(parts[1] in ("s", "r") and parts[2] == "0" and parts[1] not in trial, line)
            trial[parts[1]] = True
        elif kind in ("TIMER", "WATCH"):
            check((parts[1], parts[2]) == key and kind not in trial, line)
            trial[kind] = tuple(map(int, parts[3:]))
        elif kind in ("FLOW", "REPAIR", "ARMED"):
            check(parts[1:5] == [cc, "1000", mode, seed], line)
            if kind != "FLOW":
                check(kind not in trial and (cc in ("timer", "confirm") or parts[5] == "0"), line)
                trial[kind] = int(parts[5])
                continue
            row = dict(v.split("=") for v in parts[6:])
            check(row.pop("ver") == VERSIONS["timer" if cc == "confirm" else cc] and parts[5] not in trial["flows"], line)
            d = {k: int(v) for k, v in row.items()}
            check(d["rb"] == 131072 and 200 <= d["samples"] <= 401, line)
            check(0 <= d["gap"] <= 20000000 and 0 <= d["stall_us"] <= 20000000, line)
            check(d["rtt95"] >= d["rtt50"] > 0, line)
            trial["flows"][parts[5]] = d
    results = {}
    for cc in ccs:
        runs = {}
        for seed in seeds:
            trial = tests[cc, seed]
            check(all(x in trial for x in ("s", "r", "qdisc")), (cc, seed, path))
            if cut:
                delta = (trial["RESTORE"] - trial["CUT"]) / 1000
                check(trial["blackout"] and duration <= delta < duration + 500, delta)
            flows = trial["flows"]
            check(set(flows) == (set("1234") if mode == "multi" else {"1"}), trial)
            if cc in ("off", "third", "fourth", "fifth", "sixth", "timer", "confirm"):
                check("REPAIR" in trial, trial)
            if cc in ("fourth", "fifth", "sixth", "timer", "confirm"):
                check("ARMED" in trial, trial)
            if cc in ("sixth", "timer", "confirm"):
                check("TIMER" in trial, trial)
            stalls, rescue, probes = trial.get("TIMER", (0, 0, 0))
            copies, armed = trial.get("REPAIR", 0), trial.get("ARMED", 0)
            check(0 <= rescue <= copies <= armed and (cc in ("timer", "confirm") or not (stalls or probes)), trial)
            if mode == "multi":
                peak = rises = None
            else:
                samples, peak, raised, rises = trial["WATCH"]
                check(samples > 0 and peak >= 1 and 0 <= rises <= raised <= samples, trial)
            speeds = [d["bytes"] / 2500000 for d in flows.values()]

            def high(k):
                return max(d[k] for d in flows.values())

            def total(k):
                return sum(d[k] for d in flows.values())

            runs[seed] = (sum(speeds), high("gap") / 1000, high("stall_us") / 1000,
                          high("rwnd_us") / 1000, min(speeds), high("ack_ms"), high("frozen_us") / 1000,
                          total("rto"), total("dsack"), peak, rises, armed, stalls, probes, copies,
                          rescue, high("rtt95") / 1000, high("backoff"))
        results[cc] = runs
    return results


def report(root, stream=None):
    print("# Linux TCP, 1 Gbit/s, 200 ms, 3 s warm-up + 20 s measurement")
    print("\nMedians by profile. A dash means no per-connection RACK observer in the four-flow case.")
    if stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("profile", "cc", "seed") + FIELDS)
    for mode, confirm in ([(m, False) for m in MAIN + CUT] +
                          [(m, True) for m in MAIN + CUT[2:]]):
        tag = ("confirm-" if confirm else "") + mode
        results = read(root / (tag + "8.txt"), mode, confirm)
        print(f"\n## {tag}\n")
        print("| CC | " + " | ".join(FIELDS) + " |")
        print("|---|" + "---:|" * len(FIELDS))
        for cc, runs in results.items():
            if stream:
                for seed, row in runs.items():
                    writer.writerow((tag, cc, seed) + tuple(round(v, 4) if v is not None else "" for v in row))
            med = ["–" if col[0] is None else f"{median(col):.2f}" for col in zip(*runs.values())]
            print(f"| {cc} | " + " | ".join(med) + " |")
        print("\n| Pair | Higher Mbps | Shorter max gap | Less stalled time | Less RWND limited | Higher Mbps and shorter max gap |")
        print("|---|---:|---:|---:|---:|---:|")
        comparisons = (("timer", "off"), ("timer", "sixth"), ("sixth", "off"))
        if confirm:
            comparisons = (("confirm", "off" if mode in MAIN else "timer"),)
        for a, b in comparisons:
            pairs = [(r, results[b][s]) for s, r in results[a].items()]
            wins = [sum(x[i] < y[i] if i else x[i] > y[i] for x, y in pairs) for i in range(4)]
            wins.append(sum(x[0] > y[0] and x[1] < y[1] for x, y in pairs))
            print(f"| {a} vs {b} | " + " | ".join(f"{n}/{len(pairs)}" for n in wins) + " |")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        with Path(sys.argv[2]).open("w", newline="") as fp:
            report(Path(sys.argv[1]), fp)
    else:
        report(Path(sys.argv[1]))
