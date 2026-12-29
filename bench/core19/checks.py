"""Validate the candidate, deterministic head tests and loss-free calibration."""
from pathlib import Path
from hashlib import sha256
import csv
import re

versions = dict(old="2.0.18", new="2.0.19-sack", bbr="BBR")


def read(path, alg):
    s = Path(path).read_text()
    assert "COMPLETE" in s and not re.search(r"WARNING:|panic|BUG:", s)
    if alg != "bbr":
        sha = sha256(Path(f"guest/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {sha} /{alg}.ko" in s and "MASK 0 VERSION " + versions[alg].split("-")[0] in s
    return s


with open("head.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["test", "version", "outstanding", "sacked", "retries", "backoff", "rto_ms", "first_ms"])
    for kind in ("small", "large", "burst"):
        for alg, ver in versions.items():
            if kind == "large" and alg == "bbr":
                continue
            s = read(f"{kind}/head-1536-20-head-4-{alg}", alg)
            logs = re.findall(r"retry=(\d+) outstanding=(\d+) sacked=(\d+) rto=(\d+) backoff=(\d+)", s)
            for retry, out, sack, rto, backoff in logs:
                if (backoff if kind == "burst" else retry) == "4":
                    assert int(out)-int(sack) == (9 if kind == "burst" else 1)
                    assert int(sack) >= 16
                    w.writerow([kind, ver, out, sack, retry, backoff, int(rto)/1000,
                                re.search(r"first_ms=(\d+)", s)[1]])
                    break
            else:
                raise ValueError((kind, alg))

with open("clean.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["version", "Mbps", "retrans"])
    for alg, ver in versions.items():
        s = read(f"clean-4096-20-normal-10009-{alg}", alg)
        assert "rate 1Gbit" in s and "dropped 0," in s
        w.writerow([ver, round(int(re.search(r"\bbytes=(\d+)", s)[1])*8/20e6, 3),
                    re.search(r"\bretrans=(\d+)", s)[1]])
