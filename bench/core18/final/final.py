"""Four-way comparison, including SHA verification of the two 2.0.18 builds."""
import hashlib
import zipfile
import csv
import re
import statistics
from pathlib import Path

serial = Path("segments.py").exists()
baseline = "24f6840" if serial else "60a7d0b"

rows = []
for f in sorted(Path("data").glob("*")):
    mem, duration, profile, seed, alg = f.name.split("-")
    s = f.read_text()
    if "COMPLETE" not in s:
        print("unfinished", f)
        continue
    assert "panic" not in s and f"START {profile} {seed} {alg}" in s
    assert "WARNING:" not in s
    if alg != "bbr":
        ver = "2.0.17" if alg == "old" else "2.0.18"
        assert "MASK 0 VERSION " + ver in s
        module = Path("guest") / (alg + ".ko")
        digest = hashlib.sha256(module.read_bytes()).hexdigest()
        assert f"MODULE {digest} /{alg}.ko" in s
        assert s.count("STATS ") == (1 if duration == "20" else 2)
        if alg == "prev":
            ver = "2.0.18-" + baseline
        assert all(v == '0' for v in re.findall(r'(?:copies|probes|rescues|candidates)=(\d+)',s))
    else:
        ver = "BBR"
    def num(k, t=s):
        return int(re.search(r"\b" + k + r"=(\d+)", t)[1])
    rx = re.findall(r"TRACE R .*", s)
    tx = re.findall(r"TRACE S .*", s)
    rtt = 100 if profile == "normal" else 200
    pressure = re.findall(r"PRESSURE [rs] (\d+)",s)
    assert rx and tx and len(pressure) == (2 if duration=="20" else 4)
    assert num("rb") == 8 << 20 and num("sb") == 32 << 20
    assert s.count("seed "+seed) == len(pressure)//2
    bins = list(map(int,re.search(r"bins=([0-9,]+)",s)[1].split(",")))
    assert len(bins)==int(duration) and sum(bins)==num("bytes")
    sender = s.split("sack_span=")[1].splitlines()[0]
    r = dict(mem=mem, seconds=duration, profile=profile, seed=seed, version=ver,
             Mbps=round(num("bytes")*8/int(duration)/1e6,4),
             extra95_ms=(num("rtt95")-1000*rtt)/1000,
             gap_ms=num("gap")/1000, gaps1s=num("longsec"), pauses200=num("pauses"), short_count=num("pauses")-num("halfsec"),
             medium_count=num("halfsec")-num("longsec"),
             pause_s=num("stall_us")/1e6, rwnd_s=num("rwnd_us")/1e6,
             end_wnd=num("wnd",sender), min_rx_threshold=min(num("thresh",x) for x in rx),
             saw5824=int(any(num("wnd",x)==5824 for x in rx+tx) or num("wnd",sender)==5824),
             pressure=sum(map(int,pressure[:2])),
             unsent_MiB=round(statistics.median(num("unsent",x) for x in tx)/2**20,4),
             retrans=num("retrans"), frozen_s=num("frozen_us")/1e6,
             flow_loss_pct=0, startup_s="", stall_s="", events="", worst_seg_s="", video_pressure="")
    sent, dropped = map(int,re.search(r"(\d+) pkt \(dropped (\d+)",s).groups())
    r["flow_loss_pct"]=round(100*dropped/(sent+dropped),3)
    if duration!="20":
        v=s.split("VIDEO ")[1]
        r.update(startup_s=num("start",v)/1e6,stall_s=num("stall",v)/1e6,
                 events=num("events",v),worst_seg_s=num("max",v)/1e6,
                 video_pressure=sum(map(int,pressure[2:])))
    rows.append(r)

def save(name, data):
    if data:
        with open(name+".csv","w",newline="") as out:
            w=csv.DictWriter(out,fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)
expected = {f"1536-60-{p}-{s}-{a}" for p in ("normal", "poor")
            for s in (10009, 10211, 10427) for a in ("old", "prev", "new", "bbr")}
expected.update(f"448-20-poor-{s}-{a}" for s in (10009, 10211, 10427)
                for a in ("prev", "new"))
if len(rows) != len(expected) or {f.name for f in Path("data").iterdir()} != expected:
    raise ValueError("Incomplete or unexpected test matrix")
save("runs",rows)
summary=[]
for mem,sec,profile in [(1536,60,"poor"),(1536,60,"normal"),(448,20,"poor")]:
    for alg in ("BBR","2.0.17","2.0.18-" + baseline,"2.0.18"):
        rr=[r for r in rows if (r["mem"],r["seconds"],r["profile"],r["version"]) ==
            (str(mem),str(sec),profile,alg)]
        if not rr: continue
        vals=lambda k:[x[k] for x in rr]
        med=lambda k:round(statistics.median(vals(k)),3) if vals(k)[0]!="" else ""
        d=dict(mem=mem,seconds=sec,profile=profile,version=alg,n=len(rr))
        for k in ("Mbps","extra95_ms","gap_ms","short_count","medium_count","pause_s","rwnd_s","unsent_MiB","startup_s","stall_s"):
            d[k]=med(k)
        d.update(worst_gap_ms=max(vals("gap_ms")),gaps1s=sum(vals("gaps1s")),
                 worst_stall_s=max(vals("stall_s")),saw5824=sum(vals("saw5824")),
                 pressure=sum(vals("pressure")), min_Mbps=min(vals("Mbps")),stalled_runs=sum(bool(v) for v in vals('events')))
        summary.append(d)
        print(*d.values())
save("summary",summary)

with zipfile.ZipFile("logs.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for path in sorted(Path("data").iterdir()):
        z.write(path)
    for name in ("edge.log", "batches.log", "flow.c", "vod.c", "SHA256SUMS"):
        if Path(name).is_file():
            z.write(name)
