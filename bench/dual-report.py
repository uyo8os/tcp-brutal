"""Validate dual progress trials and report both paired wins and absolute medians."""
import csv
from pathlib import Path
from statistics import median, pstdev, mean
import sys

SEEDS = "1505 2111 2233 2377 2499 2609 2719".split()
MAIN = ("random", "burst", "multi")
CUT = ("deepackcut", "deepdatacut")
EXTRA = ("order", "native", "clean")
SOAK = tuple("soak" + m for m in MAIN)
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004", third="20005",
                fourth="20006", fifth="20007", sixth="20008", timer="20008", seventh="20009", dual="20009")
FIELDS = ("Mbps", "gap_ms", "stall_ms", "rwnd_ms", "slowest_Mbps", "ack_ms", "frozen_ms",
          "rto", "dsack", "rack_peak", "rack_rises", "armed", "stalls", "probes",
          "copies", "RTO_copies", "srtt95_ms", "max_backoff", "CV_pct", "p10_Mbps", "zero_seconds",
          "gaps_500ms", "gaps_1s", "sack_span_ms", "head_stalls", "head_copies", "rack_skips",
          "watch_skips", "worst_flow_CV_pct")


def check(ok, label):
    if not ok:
        raise ValueError(label)


def read(path, profile):
    text = path.read_text()
    lines = text.splitlines()
    cut = profile in CUT
    mode = profile[4:] if cut or profile in SOAK else profile
    seconds_measured = 60 if profile in SOAK else 20
    duration = 8000 if profile.startswith("deep") else 5000
    dev = "left" if mode == "ackcut" else "right"
    seeds = SEEDS[:3] if cut else SEEDS
    ccs = ("timer", "dual") if cut else tuple(VERSIONS)
    if profile in SOAK:
        seeds = ["3187", "3299"]
        ccs = ("timer", "dual")
    if profile in EXTRA:
        seeds = ["2821", "2933", "3041"]
        ccs = ("timer", "seventh", "dual")
        for option in ("tcp-segmentation", "generic-segmentation", "generic-receive"):
            state = "on" if profile == "native" and option != "generic-receive" else "off"
            check(any(line.startswith(f"{option}-offload: {state}") for line in lines), (option, path))
    for token in ("COMPLETE", "RACK 1", f"TIMING 3 {seconds_measured}", f"PLAN 1000 1500 {mode} " + " ".join(seeds)):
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
                if mode in ("order", "clean"):
                    check("loss " not in line and ("reorder " in line) == (mode == "order"), line)
                    loss = "reorder 0.2%" if mode == "order" else "delay 100ms"
                check(cut or (loss in line and "seed " + seed in line), line)
                trial["qdisc"] = True
        elif kind == "PRESSURE":
            check(parts[1] in ("s", "r") and parts[2] == "0" and parts[1] not in trial, line)
            trial[parts[1]] = True
        elif kind in ("TIMER", "WATCH", "DUAL"):
            check((parts[1], parts[2]) == key and kind not in trial, line)
            trial[kind] = tuple(map(int, parts[3:]))
        elif kind in ("FLOW", "REPAIR", "ARMED"):
            check(parts[1:5] == [cc, "1000", mode, seed], line)
            if kind != "FLOW":
                check(kind not in trial and (cc in ("timer", "dual") or parts[5] == "0"), line)
                trial[kind] = int(parts[5])
                continue
            row = dict(v.split("=") for v in parts[6:])
            check(row.pop("ver") == VERSIONS[cc] and parts[5] not in trial["flows"], line)
            bins = [int(x) for x in row.pop("bins").split(",")]
            d = {k: int(v) for k, v in row.items()}
            check(len(bins) == seconds_measured and min(bins) >= 0 and sum(bins) == d["bytes"], line)
            check(0 <= d["longsec"] <= d["halfsec"] <= d["pauses"], line)
            check((d["gap"] >= 500000) == bool(d["halfsec"]), line)
            check((d["gap"] >= 1000000) == bool(d["longsec"]), line)
            d["bins"] = bins
            check(d["rb"] == 131072 and 10 * seconds_measured <= d["samples"] <= seconds_measured * 20 + 1, line)
            check(0 <= d["gap"] <= seconds_measured * 1000000 and 0 <= d["stall_us"] <= seconds_measured * 1000000, line)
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
            if cc in ("off", "third", "fourth", "fifth", "sixth", "timer", "seventh", "dual"):
                check("REPAIR" in trial, trial)
            if cc in ("fourth", "fifth", "sixth", "timer", "seventh", "dual"):
                check("ARMED" in trial, trial)
            if cc in ("sixth", "timer", "seventh", "dual"):
                check("TIMER" in trial, trial)
            stalls, rescue, probes = trial.get("TIMER", (0, 0, 0))
            copies, armed = trial.get("REPAIR", 0), trial.get("ARMED", 0)
            check(0 <= rescue <= copies <= armed and (cc in ("timer", "dual") or not (stalls or probes)), trial)
            check(("DUAL" in trial) == (cc in ("dual", "seventh")), trial)
            events, repairs, skips, full = trial.get("DUAL", (0, 0, 0, 0))
            check(0 <= repairs <= events and repairs + rescue <= copies, trial)
            check(cc == "dual" or not any((events, repairs, skips, full)), trial)
            if mode == "multi":
                peak = rises = None
            else:
                samples, peak, raised, rises = trial["WATCH"]
                check(samples > 0 and peak >= 1 and 0 <= rises <= raised <= samples, trial)
            speeds = [d["bytes"] / (125000 * seconds_measured) for d in flows.values()]

            def high(k):
                return max(d[k] for d in flows.values())

            def total(k):
                return sum(d[k] for d in flows.values())

            def variation(xs):
                return 100 * pstdev(xs) / mean(xs) if sum(xs) else None

            seconds = [sum(col) / 125000 for col in zip(*(d["bins"] for d in flows.values()))]
            check(sum(seconds) > 0, trial)
            cvs = [variation(d["bins"]) for d in flows.values()]
            runs[seed] = (sum(speeds), high("gap") / 1000, high("stall_us") / 1000,
                          high("rwnd_us") / 1000, min(speeds), high("ack_ms"), high("frozen_us") / 1000,
                          total("rto"), total("dsack"), peak, rises, armed, stalls, probes, copies,
                          rescue, high("rtt95") / 1000, high("backoff"), variation(seconds),
                          sorted(seconds)[seconds_measured // 10 - 1], seconds.count(0), total("halfsec"), total("longsec"),
                          high("sack_span") / 1000, events, repairs, skips, full,
                          None if None in cvs else max(cvs))
        results[cc] = runs
    return results


def report(root, stream=None):
    print("# Linux TCP, 1 Gbit/s, 200 ms, 3 s warm-up + 20 s measurement (60 s for soak)")
    print("\nMedians by profile. A dash means no per-connection RACK observer in the four-flow case.")
    if stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(("profile", "cc", "seed") + FIELDS)
    for tag in MAIN + CUT + EXTRA + SOAK:
        results = read(root / (tag + "9.txt"), tag)
        print(f"\n## {tag}\n")
        for keys in ((0, 18, 19, 20, 1, 2, 21, 22, 23, 4, 28), (3, 5, 6, 7, 8, 9, 10, 16, 17),
                     (11, 12, 13, 14, 15, 24, 25, 26, 27)):
            print("| CC | " + " | ".join(FIELDS[i] for i in keys) + " |")
            print("|---|" + "---:|" * len(keys))
            for cc, runs in results.items():
                vals = []
                for i in keys:
                    col = [r[i] for r in runs.values()]
                    vals.append("–" if None in col else f"{median(col):.2f}")
                print(f"| {cc} | " + " | ".join(vals) + " |")
            print()
        if stream:
            for cc, runs in results.items():
                for seed, row in runs.items():
                    writer.writerow((tag, cc, seed) + tuple(round(v, 4) if v is not None else "" for v in row))
        print("| Pair | Higher Mbps | Lower CV | Higher p10 | Shorter max gap | Less stalled time | Fewer 500 ms gaps |")
        print("|---|---:|---:|---:|---:|---:|---:|")
        for b in ("seventh", "timer", "off"):
            if b not in results:
                continue
            pairs = [(r, results[b][s]) for s, r in results["dual"].items()]
            wins = [sum(x[i] > y[i] if i in (0, 19) else x[i] < y[i] for x, y in pairs)
                    for i in (0, 18, 19, 1, 2, 21)]
            print(f"| dual vs {b} | " + " | ".join(f"{n}/{len(pairs)}" for n in wins) + " |")


if __name__ == "__main__":
    if len(sys.argv) == 3:
        with Path(sys.argv[2]).open("w", newline="") as fp:
            report(Path(sys.argv[1]), fp)
    else:
        report(Path(sys.argv[1]))
