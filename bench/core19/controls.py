import csv
import hashlib
import re
from pathlib import Path

with open("controls.csv", "w", newline="") as f:
    w = csv.writer(f, lineterminator="\n")
    w.writerow(["profile", "seed", "module", "Mbps", "short", "extra95_ms", "rto"])
    files = sorted(Path("controls").glob("4096-20-*"))
    assert len(files) == 9
    for path in files:
        _, _, profile, seed, alg = path.name.split("-")
        data = path.read_text()
        sha = hashlib.sha256(Path(f"isolated/{alg}.ko").read_bytes()).hexdigest()
        assert f"MODULE {sha} /{alg}.ko" in data and "COMPLETE" in data and "MASK 0" in data
        assert f"rate 1Gbit seed {seed}" in data and "WARNING:" not in data
        def num(k):
            return int(re.search(r"\b" + k + r"=(\d+)", data)[1])
        base = 100 if profile == "normal" else 200
        w.writerow([profile, seed, alg, round(num("bytes") * 8 / 20e6, 3),
                    num("pauses") - num("halfsec"), round(num("rtt95")/1000-base, 3), num("rto")])
