"""Validate the three-hole feedback and outage trials."""
from pathlib import Path
import re
import csv
import hashlib

def checked(name, alg):
    text = Path(name).read_text()
    assert "COMPLETE" in text and not re.search("WARNING:|BUG:|panic", text)
    if alg != "bbr":
        digest = hashlib.sha256(Path(f"guest/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {digest} /{alg}.ko" in text and "sack_recovery Y" in text and ("window_guard N" in text or "MASK 0 " in text)
    return text

with open("target.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["algorithm", "feedback_ms", "backoff14_ms", "offline60_retries", "offline_end_rto_us"])
    for alg in ("new", "v19"):
        peer = checked(f"target-1536-20-feedback-14-{alg}", alg)
        assert "outstanding=218 sacked=215 " in peer
        feedback_ms = int(re.search(r"first_ms=(\d+)", peer)[1])
        trigger = int(re.search(r"time_ms=(\d+) retry=[^\n]*backoff=14\b", peer)[1])
        t = checked(f"target-1536-20-offline-14-{alg}", alg)
        assert t.count("loss 100%") == 2
        assert "outstanding=218 sacked=215" in t
        start = int(re.search(r"BEGIN retries=(\d+)", t)[1])
        stop, end = map(int, re.search(r"END retries=(\d+) backoff=\d+ rto=(\d+)", t).groups())
        w.writerow([alg, feedback_ms, trigger, stop-start, end])
