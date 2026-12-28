"""Validate serial logs from adaptive13-init and produce one row per run."""
import csv
import re
import sys
from pathlib import Path
from statistics import median

root = Path(sys.argv[1])
seeds = [10009, 10211, 9277]
versions = dict(bbr="0", ten="2000c", twelve="2000e", off="2000f", new="2000f")
hashes = set()
runs = {}
counters = "candidates copies probes rescues head_retries".split()


def values(line):
    return {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)(?= |$)", line)}


def parse(path, seconds):
    raw = path.read_text().replace("\r", "")
    assert "\nCOMPLETE\n" in raw and not re.search(r"panic|Oops:|BUG:|WARNING:|out of memory", raw, re.I), path
    small = path.name == "small.txt"
    assert raw.count("START ") == raw.count("DONE ") == (6 if small else 15)
    modules = re.findall(r"^([0-9a-f]{64})  /(new|ten|twelve)\.ko$", raw, re.M)
    assert {n for _, n in modules} == {"new","ten","twelve"} and len(modules) == 3, path
    hashes.add(tuple(sorted(modules)))
    assert len(hashes) == 1, "different binaries"
    for block in raw.split("START ")[1:]:
        ident, body = block.split("\n", 1)
        mode, seed, alg = ident.split()
        if small:
            assert mode.startswith("video") and alg in ("new", "off")
            mode = "video4"
        else:
            assert path.stem == "full-" + mode
        if alg in ("new", "off"):
            assert ("GUARD " + ("Y" if alg == "new" else "N")) in body, ident
        rx = {"video4": 4, "multi": 2, "win4": 4, "win16": 16, "win64": 64}.get(mode, 32)
        tag = (mode, int(seed), alg)
        assert tag not in runs and int(seed) in seeds and "DONE " + ident in body
        assert body.count("PRESSURE 0\n") == 2, tag
        assert f"rate 1Gbit seed {seed}" in body and "delay 100ms" in body, tag
        assert "loss 5%" in body or mode in ("burst", "clean"), tag
        if mode == "burst":
            assert "gemodel" in body, tag
        row = dict(rx_mib=rx, mode=mode, seed=seed, alg=alg, seconds=seconds)
        stats = dict(re.findall(r"^(\w+)=(\d+)$", body, re.M))
        assert alg == "bbr" or stats.get("watch_skips") == "0", tag
        row.update({k: int(stats.get(k, 0)) for k in counters})
        assert not row["copies"] and not row["candidates"], tag
        cpu = [[int(x) for x in s.split()] for s in re.findall(r"^cpu +(.+)$", body, re.M)]
        a, b = cpu
        row["busy_pct"] = round(100 * (1 - (b[3]-a[3]) / (sum(b[:8])-sum(a[:8]))), 2)
        ev = dict(re.findall(r"^EVENT (.) (\d+)$", body, re.M))
        row["injected"] = int(ev.get("X", 0))
        if mode == "repeat":
            assert row["injected"] > 0, tag
            assert re.search(r"^LOG \d+ 0$", body, re.M) and "E" not in ev, tag
        if mode.startswith("video"):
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
                assert f["rb"] == 2 * rx * 1048576 and f["sb"] == (4 if mode=="multi" else 64)*1048576
                flows.append(f)
            assert len(flows) == (16 if mode == "multi" else 1), tag
            row.update(Mbps=round(sum(f["bytes"] for f in flows)*8/seconds/1e6, 3),
                       gap_ms=max(f["gap"] for f in flows)/1000,
                       excess_ms=round(median(f["rtt95"] for f in flows)/1000-200, 3),
                       rwnd_pct=round(median(f["rwnd_us"] for f in flows)/seconds/1e4, 2))
            for k in ("longsec", "halfsec", "dsack", "retrans", "rto"):
                row[k] = sum(f[k] for f in flows)
        runs[tag] = row


for mode in ("clean", "random", "burst", "repeat", "multi", "video", "win4", "win16", "win64"):
    parse(root / f"full-{mode}.txt", 60)
    for seed in seeds:
        for alg in ("bbr", "ten", "twelve", "off", "new"):
            assert (mode, seed, alg) in runs
parse(root / "small.txt", 60)
assert len(runs) == 141
print(next(iter(hashes)))
fields = list(dict.fromkeys(k for row in runs.values() for k in row))
with (root / "runs.csv").open("w", newline="") as out:
    writer = csv.DictWriter(out, fields, lineterminator="\n")
    writer.writeheader()
    writer.writerows(runs.values())
for mode, alg in sorted(set((m, a) for m, _, a in runs)):
    group = [runs[mode, s, alg] for s in seeds]
    keys = ("start_ms", "p95_ms", "events", "stall_s") if mode.startswith("video") else (
        "Mbps", "excess_ms", "gap_ms", "longsec", "rwnd_pct", "injected")
    print(mode, alg, *(round((sum if k in {"longsec","dsack","copies","injected"} else median)(
        r[k] for r in group), 2) for k in keys))
