"""Summarize receiver goodput, sender TCP_INFO and bottleneck drops."""
import csv
import re
import sys
from pathlib import Path
from statistics import mean

writer = csv.writer(sys.stdout, lineterminator="\n")
writer.writerow("alg rate flows loss cap queue delay seed dual seconds avg_mbps last5_mbps last5_min first_ip_last5 second_ip_last5 retries drops cpu_pct".split())
for path in sorted(Path(sys.argv[1]).glob("*.log")):
    text = path.read_text()
    assert "COMPLETE" in text and not re.search("BUG:|panic|Oops:|Call Trace:", text), path
    info = re.search(r"^START (.*)", text, re.M)[1].split()
    alg, rate, flows, loss, cap, queue, delay, seed, dual = info
    assert path.stem == "-".join(info[:7] + [dual, seed]), path
    if alg != "bbr":
        assert f"2.0.{alg[1:]}\n" in text
    def rows(key):
        return [line.split()[1:] for line in text.splitlines() if line.startswith(key+" ")]
    rx, tx = rows("RX"), rows("TX")
    assert len(rx) == len(tx) >= 5
    assert all(int(a[0]) == int(b[0]) == i for i,(a,b) in enumerate(zip(rx,tx),1))
    rates = [float(x)+float(y) for _,x,y in rx]
    avgs = [mean(float(r[i]) for r in rx[-5:]) for i in (1,2)]
    retries = sum(int(r[1]) for r in tx)
    drops = int(re.search(r"pkt \(dropped (\d+)",text)[1])
    ticks = [int(b)-int(a) for a,b in zip(*rows("cpu"))]
    writer.writerow(info+[len(rx)]+[round(v,2) for v in [mean(rates),mean(rates[-5:]),min(rates[-5:]),*avgs]]+
                    [retries,drops,round(100*(1-ticks[3]/sum(ticks)),1)])
