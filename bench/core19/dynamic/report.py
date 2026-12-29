"""Run inside /lab. Validate both phases and pair by workload and seed."""
import csv
import hashlib
import re
import sys
from pathlib import Path
from statistics import median

versions = dict(old="2.0.18", prev="2.0.19-sack", new="2.0.19-dynamic", bbr="BBR")
profiles = dict(normal=100, poor=200)
seeds = (10009, 10211, 10427)


def number(key, s):
    return int(re.search(r"\b" + key + r"=(\d+)", s)[1])


def parse(profile, seed, alg, s):
    assert f"START {profile} {seed} {alg}" in s
    assert not re.search("WARNING:|panic|BUG:", s)
    assert s.count(f"rate 1Gbit seed {seed}") == 2
    assert s.count(f"delay {profiles[profile] // 2}ms ") == 2
    tx = re.findall(r"TRACE S [^\n]+", s)
    assert tx
    eligible = sum(number("unsent", line) >= 16 * number("mss", line) for line in tx)
    under = sum(number("unsent", line) < number("mss", line) for line in tx)
    if alg != "bbr":
        sha = hashlib.sha256(Path(f"guest/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {sha} /{alg}.ko" in s
        assert f"MASK 0 VERSION {versions[alg].split('-')[0]}" in s
        assert s.count("STATS copies=0 probes=0 rescues=0 candidates=0") == 2
    assert number("rb", s) == number("sb", s) == 128 << 20
    bins = list(map(int, re.search(r"bins=([\d,]+)", s)[1].split(",")))
    assert len(bins) == 60 and sum(bins) == number("bytes", s)
    seg = re.findall(r"SEG id=(\d+) first=(\d+) gap=(\d+) total=(\d+)", s)
    assert [int(x[0]) for x in seg] == list(range(1, 31))
    v = s.split("VIDEO ")[1]
    pressures = re.findall(r"PRESSURE [rs] (\d+)", s)
    assert len(pressures) == 4
    sent, drops = map(int, re.search(r"(\d+) pkt \(dropped (\d+)", s).groups())
    tails = [x for x in s.splitlines() if x.startswith("TAIL ")]
    # Sampling can identify likely late retries but not kernel callback hits.
    blocked = [x for x in tails if number("sacked", x) >= 64 and
               0 < number("outstanding", x) - number("sacked", x) <= 32 and
               number("backoff", x) >= 8 and not number("unsent", x)]
    return dict(profile=profile, seed=seed, version=versions[alg],
                Mbps=round(sum(bins) * 8 / 60e6, 3),
                loss_pct=round(100*drops/(sent+drops), 3),
                extra95_ms=round(number("rtt95", s)/1e3-profiles[profile], 3),
                short=number("pauses", s)-number("halfsec", s),
                medium=number("halfsec", s)-number("longsec", s),
                long=number("longsec", s), gap_ms=number("gap", s)/1e3,
                pause_s=number("stall_us", s)/1e6, sack_ms=number("sack_span", s)/1e3,
                retrans=number("retrans", s), rto=number("rto", s),
                memory_pressure=sum(map(int, pressures)),
                startup_s=number("start", v)/1e6, events=number("events", v),
                stall_s=number("stall", v)/1e6, worst_s=number("max", v)/1e6,
                p95_s=number("p95", v)/1e6,
                video_gap_ms=max(int(x[2]) for x in seg)/1e3,
                send_samples=len(tx), below_mss=under, at_least_16mss=eligible,
                blocked_samples=len(blocked),
                blocked_rto_ms=max((number("rto", x) for x in blocked), default=0)/1e3)


def save(name, rows):
    if not rows:
        return
    with open(name, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0], lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


rows = []
traces = []
for p in profiles:
    for seed in seeds:
        for alg in versions:
            path = Path(f"data/4096-60-{p}-{seed}-{alg}")
            s = path.read_text() if path.exists() else ""
            if "COMPLETE" not in s:
                if "--partial" in sys.argv:
                    continue
                sys.exit(f"Incomplete: {path}")
            rows.append(parse(p, seed, alg, s))
            previous = None
            for line in s.splitlines():
                if not line.startswith("TAIL "):
                    continue
                sample = {k: int(v) for k, v in re.findall(r"(\w+)=(\d+)", line)}
                state = (sample["seg"], sample["backoff"], sample["rto"])
                if sample["backoff"] and state != previous:
                    traces.append(dict(profile=p, seed=seed, version=versions[alg], **sample))
                previous = state
save("backoff.csv", traces)
save("runs.csv", rows)
if len(rows) == 24:
    stats = []
    for profile in profiles:
        for ver in versions.values():
            group = [r for r in rows if r["profile"] == profile and r["version"] == ver]
            stats.append(dict(profile=profile, version=ver, **{
                k: median(r[k] for r in group) for k in list(rows[0])[3:]},
                max_stall_s=max(r["stall_s"] for r in group),
                max_segment_s=max(r["worst_s"] for r in group)))
    save("median.csv", stats)
