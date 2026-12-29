"""Validate replay release, offline counters, and no-loss reference runs in /lab."""
from pathlib import Path
import re
import csv
import hashlib

def checked(name, alg):
    text = Path(name).read_text()
    assert "COMPLETE" in text and not re.search("WARNING:|BUG:|panic", text)
    if alg != "bbr":
        digest = hashlib.sha256(Path(f"guest/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {digest} /{alg}.ko" in text and "MASK 0 VERSION " in text
    return text

with open("target.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["algorithm", "first_ms", "rto_at_backoff13_us", "offline60_retries", "offline_end_rto_us"])
    for alg in ("prev", "new"):
        r = checked(f"target-1536-20-replay-13-{alg}", alg)
        t = checked(f"target-1536-20-offline-13-{alg}", alg)
        assert t.count("loss 100%") == 2
        assert "outstanding=1576 sacked=1558" in t
        first = int(re.search(r"first_ms=(\d+)", r)[1])
        rto = int(re.search(r"outstanding=1576 sacked=1558 rto=(\d+) backoff=13\b", r)[1])
        start = int(re.search(r"BEGIN retries=(\d+)", t)[1])
        stop, end = map(int, re.search(r"END retries=(\d+) backoff=\d+ rto=(\d+)", t).groups())
        w.writerow([alg, first, rto, stop-start, end])

with open("clean.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["algorithm", "Mbps", "retrans"])
    for alg in ("old", "prev", "new", "bbr"):
        s = checked(f"clean-4096-20-normal-10009-{alg}", alg)
        assert "rate 1Gbit" in s and "dropped 0," in s
        w.writerow([alg, round(int(re.search(r"\bbytes=(\d+)", s)[1])*8/20e6, 3),
                    re.search(r"\bretrans=(\d+)", s)[1]])
