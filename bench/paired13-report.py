"""Validate serial logs from paired13-init and produce one row per run."""
import csv
import re
import sys
from pathlib import Path
from statistics import median

root = Path(sys.argv[1])
seeds = [10009, 10211, 9277]
versions = dict(bbr="0", ten="2000c", twelve="2000e", off="2000f", new="2000f",
                profile="2000f", prior="2000f", silent="2000f", hook="2000f", original="2000f", bare="2000f", active="2000f", paced="2000f")
runs = {}
counters = "candidates copies probes rescues head_retries first_retry rack_newer dsack_live replaced advanced scan_ns lock_ns copy_ns stats_ns locks max_lock".split()


def values(line):
    return {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)(?= |$)", line)}


def parse(path, seconds):
    raw = path.read_text().replace("\r", "")
    assert "\nCOMPLETE\n" in raw and not re.search(r"panic|Oops:|BUG:|WARNING:|out of memory", raw, re.I), path
    assert raw.count("START ") == raw.count("DONE ")
    for block in raw.split("START ")[1:]:
        ident, body = block.split("\n", 1)
        mode, seed, alg = ident.split()
        if path.name == "wide.txt":
            mode = "wide"
        tag = (mode, int(seed), alg)
        assert tag not in runs and int(seed) in seeds and "DONE " + ident in body
        assert body.count("PRESSURE 0\n") == 2, tag
        assert f"rate 1Gbit seed {seed}" in body and "delay 100ms" in body, tag
        assert "loss 5%" in body or mode in ("burst", "clean"), tag
        if mode == "burst":
            assert "gemodel" in body, tag
        row = dict(mode=mode, seed=seed, alg=alg, seconds=seconds)
        stats = dict(re.findall(r"^(\w+)=(\d+)$", body, re.M))
        assert alg == "bbr" or stats.get("watch_skips") == "0", tag
        row.update({k: int(stats.get(k, 0)) for k in counters})
        cpu = [[int(x) for x in s.split()] for s in re.findall(r"^cpu +(.+)$", body, re.M)]
        a, b = cpu
        row["busy_pct"] = round(100 * (1 - (b[3]-a[3]) / (sum(b[:8])-sum(a[:8]))), 2)
        ev = dict(re.findall(r"^EVENT (.) (\d+)$", body, re.M))
        row["injected"] = int(ev.get("X", 0))
        if mode == "repeat":
            assert re.search(r"^LOG \d+ 0$", body, re.M) and "E" not in ev, tag
        if mode == "video":
            v = values(re.search(r"^VIDEO .+$", body, re.M)[0])
            row.update(start_ms=v["start"]/1000, p95_ms=v["p95"]/1000,
                       worst_ms=v["max"]/1000, events=v["events"], stall_s=v["stall"]/1e6)
        else:
            flows = []
            for i, line in enumerate(re.findall(r"^FLOW .+$", body, re.M), 1):
                assert line.startswith(f"FLOW {i} ") and f"ver={versions[alg]} " in line, tag
                f = values(line)
                bins = list(map(int, re.search(r"bins=(\S+)", line)[1].split(",")))
                assert len(bins) == seconds and sum(bins) == f["bytes"] and f["samples"] > 10 * seconds, tag
                flows.append(f)
            assert len(flows) == (16 if mode == "multi" else 1), tag
            row.update(Mbps=round(sum(f["bytes"] for f in flows)*8/seconds/1e6, 3),
                       gap_ms=max(f["gap"] for f in flows)/1000,
                       excess_ms=round(median(f["rtt95"] for f in flows)/1000-200, 3),
                       rwnd_pct=round(median(f["rwnd_us"] for f in flows)/seconds/1e4, 2))
            for k in ("longsec", "halfsec", "dsack", "retrans", "rto"):
                row[k] = sum(f[k] for f in flows)
        runs[tag] = row


for mode in ("clean", "random", "burst", "repeat", "multi", "video"):
    parse(root / f"full-{mode}.txt", 60)
    for seed in seeds:
        for alg in ("bbr", "ten", "twelve", "off", "new"):
            assert (mode, seed, alg) in runs
if (root / "profile.txt").exists():
    parse(root / "profile.txt", 20)
if (root / "ablate.txt").exists():
    parse(root / "ablate.txt", 20)
if (root / "wide.txt").exists():
    parse(root / "wide.txt", 60)
if (root / "paced.txt").exists():
    parse(root / "paced.txt", 60)
if (root / "guard.txt").exists():
    parse(root / "guard.txt", 60)
fields = list(dict.fromkeys(k for row in runs.values() for k in row))
with (root / "runs.csv").open("w", newline="") as out:
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(runs.values())
for mode, alg in sorted(set((m, a) for m, _, a in runs)):
    group = [runs[mode, s, alg] for s in seeds]
    keys = ("start_ms", "p95_ms", "events", "stall_s") if mode == "video" else (
        "Mbps", "excess_ms", "gap_ms", "longsec", "dsack", "copies", "injected")
    print(mode, alg, *(round((sum if k in {"longsec","dsack","copies","injected"} else median)(
        r[k] for r in group), 2) for k in keys))
