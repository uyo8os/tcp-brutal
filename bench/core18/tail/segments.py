"""Summarize the serial VOD trials without combining different module builds."""
import csv
import re
from pathlib import Path

rows = []
for path in sorted(Path("data").glob("1536-60-*")):
    _, _, profile, seed, alg = path.name.split("-")
    text = path.read_text()
    if "COMPLETE" not in text:
        continue
    segments = re.findall(r"SEG id=(\d+) first=(\d+) gap=(\d+) total=(\d+)", text)
    probes = re.findall(r"TAIL seg=(\d+) elapsed=(\d+) outstanding=(\d+) sacked=(\d+) lost=(\d+) backoff=(\d+) rto=(\d+) unsent=(\d+)", text)
    assert sorted(int(x[0]) for x in segments) == list(range(1, 31)), path
    assert max(int(x[3]) for x in segments) == int(re.search(r"VIDEO .*?max=(\d+)", text)[1])
    for seg, first, gap, total in segments:
        samples = [tuple(map(int, x)) for x in probes if x[0] == seg]
        peak = max(samples, key=lambda x: (x[5], x[6]), default=(None,)*8)
        rows.append(dict(profile=profile, seed=seed, alg=alg, segment=seg,
                         first_ms=int(first)/1000, gap_ms=int(gap)/1000,
                         total_ms=int(total)/1000, tail_samples=len(samples),
                         backoff=peak[5], rto_us=peak[6], outstanding=peak[2],
                         sacked=peak[3], lost=peak[4], unsent=peak[7]))
with open("segments.csv", "w", newline="") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
for alg in ("old", "prev", "new", "bbr"):
    rr = [x for x in rows if x["profile"] == "poor" and x["alg"] == alg]
    if rr:
        print(alg, len(rr), "over4s", sum(x["total_ms"] > 4000 for x in rr),
              "worst", max(rr, key=lambda x: x["total_ms"]))

assert len(rows) == 720, "Incomplete segment matrix"
