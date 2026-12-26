"""Validate the ten loss experiments and report paired receiver metrics."""
from pathlib import Path
from statistics import median
from collections import defaultdict
import sys

profiles = {
    "fair5": ("fair", 3),
    "ctl5": ("controlled", 3),
    "rack5": ("rack", 6),
    "main5": ("random", 6),
    "clean5": ("clean", 3),
    "burst5": ("burst", 3),
    "multi5": ("multi", 3),
    "diag5": ("diag", 3),
    "auto5": ("autotune", 3),
    "shadow5": ("shadow", 6),
}
version = dict(fixed="20005",fixedcopy="20005",static="20004",bbr="0", base="20002", first="20003", off="20004", second="20004",
               auto="20004",auto2="20004",dry="20004",third="20005",repair="20005")
special = dict(fair="bbr base first off third",controlled="third fixed repair fixedcopy",rack="second static",shadow="off dry second",diag="off second auto auto2",autotune="base off third repair")
def require(ok, label):
    if not ok:
        raise ValueError(label)

def read(path, mode, repeats):
    text = path.read_text()
    require("COMPLETE" in text and not any(s in text for s in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:")),path)
    seeds = [str(x*101) for x in (range(7,10) if mode in ("controlled","fair") else range(1,repeats+1))]
    algs = special.get(mode,"bbr base first off second third repair").split()
    require("PLAN 1000 1500 "+mode+" "+" ".join(seeds) in text,path)
    flows = defaultdict(dict)
    copies = {}
    setting = ""
    for line in text.splitlines():
        if line.startswith("net.ipv4.tcp_recovery = "): setting=line.split()[-1]
        if line.startswith(("FLOW ","REPAIR ")):
            kind, alg, rate, test, seed, idx, *items = line.split()
            require(alg in algs and rate == "1000" and test == ("random" if mode in special else mode) and seed in seeds,line)
            if mode=="fair":
                require(setting=="3",line)
            if mode in ("rack","controlled"):
                require(setting == ("3" if alg in ("static","fixed","fixedcopy") else "1"),line)
            key = alg,seed
            if kind == "REPAIR":
                require(key not in copies and (alg in ("dry","second","auto2","repair","static","fixedcopy") or idx=="0"),line)
                copies[key]=int(idx)
                continue
            data = dict(x.split("=") for x in items)
            require(data.pop("ver")==version[alg] and idx not in flows[key],line)
            d = {k:int(v) for k,v in data.items()}
            require(d['samples']>=50 and d['rtt95']>=d['rtt50']>0 and 0<=d['gap']<=6000000,line)
            if mode!="autotune" and alg not in ("auto","auto2"):
                require(d["rb"]==d["sb"]==134217728,line)
            flows[key][idx]=d
    result={}
    for alg in algs:
        runs=[]
        for seed in seeds:
            key=alg,seed
            group=flows[key]
            require(set(group)==(set("1234") if mode=="multi" else {"1"}),key)
            if alg not in ("base","first","bbr"):
                require(key in copies,key)
            rows=list(group.values())
            def worst(k): return max(row[k] for row in rows)/1000
            def total(k): return sum(row[k] for row in rows)
            runs.append((total('bytes')/750000,worst('gap'),worst('stall_us'),worst('rtt95'),
                         worst('rwnd_us'),total('dsack'),total('rto'),copies.get(key,0)))
        result[alg]=runs
    return result

def report(root):
    print("# Linux TCP / 1000 Mbps / 200 ms / MTU 1500")
    for file,(mode,count) in profiles.items():
        data=read(root/(file+".txt"),mode,count)
        print(f"\n## {mode} ({count} seeds)\n")
        print("| Controller | Mbps | Range | Worst gap ms | Stalled ms | SRTT p95 ms | RWND limited ms | DSACK | RTO | Copies or dry candidates |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for alg, runs in data.items():
            speeds=[r[0] for r in runs]
            speed,*others=map(median,zip(*runs))
            print(f"| {alg} | {speed:.2f} | {min(speeds):.2f}–{max(speeds):.2f} | "+" | ".join(f"{v:.1f}" for v in others)+" |")
        if mode in ("shadow","random","autotune","rack","controlled","fair"):
            print("\n| Pair | Throughput wins | Shorter worst gap |")
            print("|---|---:|---:|")
            for a,b in [("fixed","third"),("fixedcopy","repair"),("fixedcopy","fixed"),("static","second"),("second","off"),("dry","off"),("second","dry"),("third","base"),("third","off"),("repair","third")]:
                if a in data and b in data:
                    pairs=list(zip(data[a],data[b]))
                    print(f"| {a} vs {b} | {sum(x[0]>y[0] for x,y in pairs)}/{count} | {sum(x[1]<y[1] for x,y in pairs)}/{count} |")
if __name__=="__main__":
    report(Path(sys.argv[1]))
