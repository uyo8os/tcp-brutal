"""Read the serial logs produced by run.ps1. Reject partial matrices by default."""
from pathlib import Path
import csv
import hashlib
import re
import sys

root = Path(sys.argv[1])
partial = "--partial" in sys.argv
fields = "line seed alg Mbps loss_pct extra95_ms pauses pause_s maxgap_ms retrans dsack startup_s events stall_s worst_s cpu_pct pressure_s pressure_r".split()
writer = csv.writer(sys.stdout, lineterminator="\n")
writer.writerow(fields)
for line in ["normal", "poor"]:
    for seed in [10009, 10211, 10427]:
        for alg in ["v2", "v21", "v20", "bbr"]:
            path = root / f"{line}-{seed}-{alg}.log"
            if partial and not path.exists():
                continue
            s = path.read_text()
            if partial and "COMPLETE" not in s:
                continue
            assert "COMPLETE" in s and f"START {line} {seed} {alg}" in s
            assert not re.search("BUG:|panic|Oops:|Call Trace:", s)
            assert s.count(f"rate 1Gbit seed {seed}") == 2
            assert s.count("delay 50ms loss 1%" if line == "normal" else "delay 100ms loss gemodel") == 2
            assert s.count("PRESSURE ") == 4
            assert len(re.findall("^SEG id=",s,re.M)) == 6
            if alg != "bbr":
                version = 0x20000 + int(alg[1:])
                assert f"ver={version:x} " in s
                m = re.search(r"MODULE ([a-f0-9]{64}) /"+alg+r"\.ko", s)
                assert m
                if (root / (alg+".ko")).exists():
                    assert m[1] == hashlib.sha256((root / (alg+".ko")).read_bytes()).hexdigest()
            def val(key, part=s):
                return int(re.search(r"\b"+key+r"=(\d+)",part)[1])
            bins = [int(x) for x in re.search(r"bins=([\d,]+)",s)[1].split(",")]
            assert len(bins)==10 and sum(bins)==val("bytes")
            packets, drops = map(int,re.search(r"(\d+) pkt \(dropped (\d+)",s).groups())
            video = s.split("VIDEO ")[1]
            assert val("max",video)==max(map(int,re.findall(r"SEG .*?total=(\d+)",s)))
            cpu = [[int(i) for i in r.split()] for r in re.findall(r"^cpu  (.*)",s,re.M)]
            ticks = [b-a for a,b in zip(*cpu)]
            writer.writerow([line,seed,alg,round(sum(bins)*8/1e7,3),round(100*drops/(packets+drops),3),
                round(val("rtt95")/1000-(100 if line=="normal" else 200),3), val("pauses"),val("stall_us")/1e6,
                val("gap")/1000,val("retrans"),val("dsack"),val("start",video)/1e6,val("events",video),
                val("stall",video)/1e6,val("max",video)/1e6,round(100*(1-ticks[3]/sum(ticks)),1),
                *[max(map(int,re.findall(r"PRESSURE "+side+r" (\d+)",s))) for side in ("s","r")]])
