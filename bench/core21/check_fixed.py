"""Validate SACK gap, release timestamps and the bidirectional outage."""
import csv
from pathlib import Path
import sys
import re

root = Path(sys.argv[1])
w = csv.writer(sys.stdout, lineterminator="\n")
w.writerow(["trial", "block_ms", "v20_wait_ms", "v21_wait_ms", "saved_ms",
            "v20_retrans", "v21_retrans"])
for test, times in [("fixed", [1550,2600,3600,4500,2]), ("late",[1550,2250,3200,5200,5600,6400])]:
    results = {}
    for version in ("v20","v21"):
        text = (root / f"{test}-10009-{version}.log").read_text()
        assert "COMPLETE" in text and not re.search("BUG:|panic|Oops:|Call Trace:",text)
        parts = text.split(f"CASE {version} ")[1:]
        assert [int(p.split()[0]) for p in parts] == times
        for t,s in zip(times,parts):
            assert "out=138 sack=135 " in s
            if t == 2:
                start,cut = map(int,re.search(r"CUT retries=(\d+) ms=(\d+)",s).groups())
                end = int(re.search(r"OFFLINE retries=(\d+)",s)[1])
                result = [(int(ms)-cut,int(n)-start) for ms,n in re.findall(r"ms=(\d+) retry=(\d+)",s) if int(n)>start]
                print(version, "relative to cut request", result, file=sys.stderr)
                assert result[-1][1] == end-start
                results[version,t] = ("",end-start)
            else:
                released,wait,total=map(int,re.search(r"release_ms=(\d+) delivery_ms=(\d+) first_ms=(\d+)",s).groups())
                assert abs(released-t)<40 and abs(released+wait-total)<=2
                results[version,t]=(wait,int(re.search(r"DONE retries=(\d+)",s)[1]))
    for t in times:
        a,x=results["v20",t]
        b,y=results["v21",t]
        w.writerow([test if t !=2 else "outage",t if t!=2 else 60000,a,b,a-b if t!=2 else "",x,y])
