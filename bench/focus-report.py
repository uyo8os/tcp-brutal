"""Validate the v8 guests and join receiver gaps to native tracepoint samples."""
from pathlib import Path
from statistics import median, mean, pstdev
import csv
import sys

MAIN = ("random", "burst", "multi")
SEEDS = [2233, 2719, 3187, 3299, 3491]
LONG = [3671, 3889, 4001]
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004", third="20005",
                fourth="20006", fifth="20007", sixth="20008", timer="20008", seventh="20009",
                dual="20009", eighth="2000a", focus="2000a", guard="2000a", defer="2000a")
TRACE = "samples peak raised rises native head repeats failures dsack_full since span una steps sack_count retries last_tx rack_us rack_seq".split()
RETRY = "tx_us tx_rack_us tx_seq tx_rack_seq tx_steps tx_dsack tx_rto".split()
STATS = dict(DUAL="blocked sent_head rack_skip watch_skip", TIMER="stalls rescue probes",
             DETAIL="head_tx replaced deferred ack_after dsack_after", REPAIR="copies", ARMED="armed")


def check(ok, where):
    if not ok:
        raise ValueError(where)


def decode(line, keys, values):
    check(len(keys) == len(values), line)
    data = dict(zip(keys, map(int, values)))
    check(min(data.values()) >= 0, line)
    return data


def read(path, mode, long, guarded, inject=False):
    seconds = 60 if long else 36
    seeds = LONG if long else SEEDS
    ccs = [guarded] if guarded else (["dual", "focus"] if long else list(VERSIONS)[:-2])
    if inject:
        ccs, seeds = (["defer"] if guarded else ["dual","focus","guard"]), SEEDS[:3]
    n = 8 if mode == "multi" else 1
    text = path.read_text()
    lines = text.splitlines()
    for bad in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:", "Out of memory", "RTNETLINK", "failed"):
        check(bad not in text, (path, bad))
    for token in ("COMPLETE", "RACK 1", f"TIMING 3 {seconds}", f"PLAN 1000 1500 {mode} " + " ".join(map(str, seeds))):
        check(lines.count(token) == 1, (path, token))
    trials = {}
    trial = None
    for line in lines:
        a = line.split()
        if not a:
            continue
        k = a[0]
        if k == "START":
            _, cc, rate, test, seed = a
            key = (cc, int(seed))
            check(rate == "1000" and test == mode and key not in trials, line)
            trials[key] = trial = {"FLOW": {}, "TRACE": {}, "RETRY": {}}
        elif trial is None:
            continue
        elif k in ("FLOW", "TRACE", "RETRY"):
            if k == "FLOW":
                check(a[1:5] == [cc, rate, test, seed], line)
                f = int(a[5])
                vals = dict(x.split("=") for x in a[6:])
                check(vals.pop("ver") == VERSIONS[cc], line)
                bins = list(map(int, vals.pop("bins").split(",")))
                data = {key: int(v) for key, v in vals.items()}
                check(len(bins) == seconds and min(bins) >= 0 and sum(bins) == data["bytes"], line)
                check(data["rb"] == 131072 and seconds*10 <= data["samples"] <= seconds*20+1, line)
                check(data["start"] <= data["gap_at"] <= data["start"] + seconds*1000000 - data["gap"], line)
                check(data["gap"] <= seconds*1000000 and data["stall_us"] <= seconds*1000000, line)
                check(data["rtt95"] >= data["rtt50"] > 0, line)
                check(0 <= data["longsec"] <= data["halfsec"] <= data["pauses"], line)
                check((data["gap"] >= 500000) == bool(data["halfsec"]), line)
                check((data["gap"] >= 1000000) == bool(data["longsec"]), line)
                data["bins"] = bins
            else:
                f = int(a[1])
                data = decode(line, TRACE if k == "TRACE" else RETRY, a[2:])
            check(1 <= f <= n and f not in trial[k], line)
            trial[k][f] = data
        elif k == "INJECT":
            check(inject and k not in trial, line)
            trial[k] = decode(line, "eligible dropped matched advanced superseded extra pending".split(), a[1:])
        elif k == "PRESSURE":
            check(a[1] in ("s", "r") and a[1] not in trial and a[2] == "0", line)
            trial[a[1]] = True
        elif k == "qdisc":
            loss = "gemodel p 1% r 9%" if mode == "burst" else "loss 5%"
            check(all(t in line for t in ("netem", "delay 100ms", "rate 1Gbit", loss, "seed "+seed)), line)
            check(k not in trial, line)
            trial[k] = True
        elif k in STATS:
            expect = [cc, rate, test, seed] if k in ("REPAIR", "ARMED") else [cc, seed]
            check(a[1:1+len(expect)] == expect and k not in trial, line)
            trial[k] = decode(line, STATS[k].split(), a[1+len(expect):])
    check(set(trials) == {(c, s) for c in ccs for s in seeds}, path)
    for (cc, seed), t in trials.items():
        tag = dict(mode=mode, seconds=seconds, cc=cc, seed=seed)
        check(all(k in t for k in ("s", "r", "qdisc")), tag)
        check(len(t["FLOW"]) == len(t["TRACE"]) == n, tag)
        for k, start in (("REPAIR","off"), ("ARMED","fourth"), ("TIMER","sixth"), ("DUAL","seventh"), ("DETAIL","eighth")):
            if list(VERSIONS).index(cc) >= list(VERSIONS).index(start):
                check(k in t, (tag,k))
        counters = {k: 0 for col in STATS.values() for k in col.split()}
        for k in STATS:
            counters.update(t.get(k, {}))
        c = counters
        check(not c["watch_skip"] and c["sent_head"] <= c["blocked"], tag)
        check(c["rescue"] + c["sent_head"] <= c["copies"] <= c["armed"], tag)
        check(max(c["ack_after"], c["dsack_after"]) <= c["sent_head"], tag)
        check(cc in ("timer","dual","focus","guard","defer") or not any(c.values()), tag)
        flows = []
        for i,d in t["FLOW"].items():
            r = t["TRACE"][i]
            check(0 < r["samples"] and 1 <= r["peak"] and r["rises"] <= r["raised"] <= r["samples"], tag)
            check(r["repeats"] <= r["head"] <= r["native"] and bool(r["head"]) == (i in t["RETRY"]), tag)
            # tcp_probe samples the current TCP state, not an ACK commit event.
            # Overlap is temporal evidence only, even if it covers the entire gap.
            overlap = max(0, min(d["gap_at"]+d["gap"],r["since"]+r["span"]) - max(d["gap_at"],r["since"]))
            flows.append(dict(**tag, flow=i, gap_at=d["gap_at"], gap_us=d["gap"], overlap_us=overlap,
                              dsack=d["dsack"], rto=d["rto"], retrans=d["retrans"], **r, **t["RETRY"].get(i, {})))
        rows = list(t["FLOW"].values())
        speeds = [sum(b)/125000 for b in zip(*(d["bins"] for d in rows))]
        check(mean(speeds)>0, tag)
        out = dict(**tag, Mbps=mean(speeds), cv=100*pstdev(speeds)/mean(speeds),
                   p10=sorted(speeds)[(seconds+9)//10-1], slowest=min(d["bytes"] for d in rows)/125000/seconds,
                   gap=max(d["gap"] for d in rows)/1000, stalled=max(d["stall_us"] for d in rows)/1000,
                   peak=max(f["peak"] for f in flows), **counters)
        for k in ("dsack","rto","retrans","halfsec","longsec"):
            out[k] = sum(d[k] for d in rows)
        for k in ("native","head","repeats","rises","failures"):
            out[k] = sum(f[k] for f in flows)
        if inject:
            z = t["INJECT"]
            check(z["eligible"]//4 == z["dropped"] >= z["matched"], tag)
            check(z["matched"] == z["advanced"]+z["superseded"]+z["pending"], tag)
            check(z["matched"]+z["extra"] >= c["copies"], tag)
            out.update(z)
        yield out, flows


def write_csv(path, rows):
    with path.open("w", newline="") as h:
        w = csv.DictWriter(h, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
        w.writeheader()
        w.writerows([{k: round(v,4) if isinstance(v,float) else v for k,v in r.items()} for r in rows])


def windows(root):
    path = root/"window10.txt"
    rows = list(read(path,"random",False,"defer",True))
    expected = {r["seed"]:r["dropped"] for r,f in rows}
    records = []
    for line in path.read_text().splitlines():
        if line.startswith("START "):
            seed = int(line.split()[-1])
        if line.startswith("WINDOW "):
            keys = "seq sent retry srtt steps next_steps pending newer window delta_dsack".split()
            e = decode(line, keys, line.split()[1:])
            check(e["srtt"] and (not e["retry"] or e["retry"]>=e["sent"]), line)
            e["seed"] = seed
            e["elapsed"] = e["retry"]-e["sent"] if e["retry"] else None
            e["margin"] = e["srtt"] + max(10000, e["srtt"]//8)
            e["before_margin"] = None if not e["retry"] else int(e["elapsed"] < e["margin"])
            records.append(e)
    for seed,n in expected.items():
        check(sum(e["seed"]==seed for e in records) == n, seed)
    write_csv(root/"windows.csv",records)


def report(root):
    windows(root)
    runs, flows = [], []
    notes = ["# 1000 Mbps, 200 ms RTT, 3 s warm-up", "",
             "Throughput, CV, p10, slowest flow, maximum gap per run, worst stalled time and peak RACK steps are medians.",
             "Other columns are totals. All times in ms. RACK and module counters include warm-up.",
             "guard and defer run in separate guests. See [method and caveats](../FOCUS.zh.md)."]
    for long in (False,True):
        for mode in MAIN:
            data = {}
            for guarded in ("","guard","defer"):
                name = guarded + ("long" if long else "") + mode + "10.txt"
                for r,f in read(root/name, mode, long, guarded):
                    runs.append(r)
                    flows.extend(f)
                    data.setdefault(r["cc"],{})[r["seed"]] = r
            notes += ["", f"## {mode}, {60 if long else 36} s", ""]
            med = "Mbps cv p10 slowest gap stalled peak".split()
            for keys in (med+"halfsec longsec dsack rto".split(),
                         "native head repeats failures rises armed blocked rack_skip copies sent_head ack_after dsack_after".split()):
                notes.extend(["| cc | "+" | ".join(keys)+" |","|---|"+"---:|"*len(keys)])
                for cc in VERSIONS:
                    if cc not in data:
                        continue
                    vals = []
                    for k in keys:
                        col = [r[k] for r in data[cc].values()]
                        vals.append(f"{median(col):.2f}" if k in med else str(sum(col)))
                    notes.append(f"| {cc} | "+" | ".join(vals)+" |")
                notes.append("")
            notes.extend(["| defer vs | higher Mbps | lower CV | shorter gap | fewer 1 s gaps | fewer DSACK | lower peak |",
                          "|---|---:|---:|---:|---:|---:|---:|"])
            for cc in ("dual","guard","focus","timer","off"):
                if cc in data:
                    pairs = [(r,data[cc][s]) for s,r in data["defer"].items()]
                    wins = [sum(x[k]>y[k] if k=="Mbps" else x[k]<y[k] for x,y in pairs)
                            for k in ("Mbps","cv","gap","longsec","dsack","peak")]
                    notes.append(f"| {cc} | "+" | ".join(f"{w}/{len(pairs)}" for w in wins)+" |")
    check(len(runs)==261 and len(flows)==870, (len(runs),len(flows)))
    injections = list(read(root/"inject10.txt", "random", False, False, True))
    injections.extend(read(root/"deferinject10.txt", "random", False, "defer", True))
    write_csv(root/"inject.csv",[r for r,f in injections])
    churn = (root/"deferchurn.txt").read_text().splitlines()
    check(churn.count("PASS pairs=128 switches=512 verified=64") == 10 and churn.count("0") == 10
          and [x for x in churn if x.startswith("UNLOADED")] == [f"UNLOADED {i}" for i in range(1,11)]
          and "COMPLETE" in churn and not any(b in line for b in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:") for line in churn), "churn")
    write_csv(root/"runs.csv",runs)
    write_csv(root/"flows.csv",flows)
    (root/"summary.md").write_text("\n".join(notes)+"\n")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
