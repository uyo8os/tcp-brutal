"""Validate paired QEMU logs in /lab/data, including the loaded module identity."""
import csv
import hashlib
from pathlib import Path
import re
import sys

def parse(f):
    _, duration, line, seed, alg = f.name.split("-")
    sec = int(duration)
    nseg = {20: 8, 60: 30}[sec]
    s = f.read_text()
    assert "COMPLETE" in s and not re.search("BUG:|WARNING:|panic", s)
    assert f"START {line} {seed} {alg}" in s
    assert s.count(f"rate 1Gbit seed {seed}") == 2
    rtt = dict(normal=100, poor=200)[line]
    assert s.count(f"delay {rtt//2}ms ") == 2

    def val(key, text=s):
        return int(re.search(r"\b"+key+r"=(\d+)", text)[1])

    if alg != "bbr":
        digest = hashlib.sha256(Path(f"guest/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {digest} /{alg}.ko" in s
        version = 20 if alg == "new" else int(alg[1:])
        assert f"ver={0x20000+version:x} " in s
        assert not re.search(r"^(redundancy|confirm_rto|window_guard) Y", s, re.M)
        if alg == "new":
            assert "window_guard N" in s and "MASK " not in s
            assert "redundancy " not in s and "confirm_rto " not in s
            assert "sack_recovery Y" in s
        if alg == "v19":
            assert "MASK 0 VERSION " in s and "sack_recovery Y" in s
            assert s.count("STATS copies=0 probes=0 rescues=0 candidates=0") == 2
    assert val("rb") == val("sb") == 128 << 20
    bins = list(map(int, re.search(r"bins=([\d,]+)", s)[1].split(",")))
    assert len(bins) == sec and sum(bins) == val("bytes")
    segs = re.findall(r"SEG id=(\d+) first=(\d+) gap=(\d+) total=(\d+)", s)
    assert [int(x[0]) for x in segs] == list(range(1, nseg+1))
    video = s.split("VIDEO ")[1]
    assert val("max", video) == max(int(x[-1]) for x in segs)
    pressure = re.findall(r"PRESSURE [rs] (\d+)", s)
    assert len(pressure) == 4
    sent, drops = map(int, re.search(r"(\d+) pkt \(dropped (\d+)", s).groups())
    return dict(line=line, seed=seed, seconds=sec, segments=nseg, alg=alg,
                Mbps=round(8*sum(bins)/sec/1e6, 3), loss_pct=round(100*drops/(sent+drops), 3),
                extra95_ms=round(val("rtt95")/1000-rtt, 3), pauses=val("pauses"),
                pause_s=val("stall_us")/1e6, gap_ms=val("gap")/1000,
                long=val("longsec"), retrans=val("retrans"), pressure=sum(map(int,pressure)),
                startup_s=val("start",video)/1e6, events=val("events",video),
                stall_s=val("stall",video)/1e6, worst_s=val("max",video)/1e6)

rows = []
for f in sorted(Path("data").glob("4096-*")):
    if f.name.split("-")[-1] not in ("bbr", "v2", "v19", "new"):
        continue
    try:
        rows.append(parse(f))
    except Exception:
        print("Invalid or incomplete:", f, file=sys.stderr)
        raise
expected = {(line, seed, alg) for line in ("normal", "poor")
            for seed in ("10009", "10211", "10427")
            for alg in ("bbr", "v2", "v19", "new")}
assert len(rows) == len(expected) == 24
assert {(r["line"], r["seed"], r["alg"]) for r in rows} == expected
assert all(r["seconds"] == 60 for r in rows)
writer = csv.DictWriter(sys.stdout, fieldnames=rows[0].keys(), lineterminator="\n")
writer.writeheader()
writer.writerows(rows)
