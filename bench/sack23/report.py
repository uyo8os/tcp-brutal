"""Audit the four-way experiment and report means over matched runs."""
from collections import defaultdict
from pathlib import Path
from statistics import mean
import re
import sys

root = Path(__file__).resolve().parent
modules = {'lean':'bcfdcdb64626a966', 'sack':'1538a1af2cbc57ab',
           'v22':'d4f2b6c6c8c3ccac', 'bbr':None}
rows = defaultdict(list)
timeouts = defaultdict(list)
for batch in ['results','repeat']:
    for line in ['ordinary','poor']:
        for mode in ['bulk','multi','video']:
            if batch=='repeat' and line=='ordinary':
                continue
            seeds = [10009,10211,15233] if line=='ordinary' else (
                [15233,26317] if mode=='video' else [10009,10211])
            for seed in seeds:
                for alg,sha in modules.items():
                    prefix = '' if mode=='video' else mode+'-'
                    f = root/batch/f'{alg}-{prefix}{line}-{seed}-800.log'
                    if '--partial' in sys.argv and not f.exists():
                        continue
                    s = f.read_text()
                    assert 'COMPLETE' in s and f'START {alg} {line} {seed} 800' in s, f
                    assert not sha or 'MODULE '+sha in s, f
                    cc = 'brutal' if sha else 'bbr'
                    assert set(re.findall(r'cc=(\w+)',s)) == {cc}, f
                    seg = [tuple(map(int,r)) for r in re.findall(
                        r'^SEG \d+ first=\d+ gap=(\d+) idle=\d+ total=(\d+) stall=(\d+)',s,re.M)]
                    assert len(seg)==dict(video=6,bulk=1,multi=4)[mode], f
                    rtos = list(map(int,re.findall(r'^STATS rto=(\d+)',s,re.M)))
                    assert len(rtos)==(4 if mode=='multi' else 1), f
                    timeouts[line,alg,mode].extend(rtos)
                    if mode=='video' and '--detail' in sys.argv:
                        # A sampled state cannot show quiet time or prove the callback fired.
                        samples = set()
                        for fields in re.findall(r'^TCP seg=(\d+) ms=\d+ out=(\d+) sack=(\d+) lost=(\d+) back=(\d+) rto=(\d+) unsent=(\d+) wnd=(\d+)',s,re.M):
                            idx,out,sacked,lost,back,rto,unsent,wnd = map(int,fields)
                            holes = out-sacked
                            if back and holes==lost and not unsent and wnd and sacked>=64 and max(3,out//16)<holes<=min(32,out//5):
                                samples.add((idx,out,sacked,lost,back,rto))
                        for sample in sorted(samples):
                            print('DENSE_SAMPLE',batch,f.stem,*sample)
                    if mode=='multi':
                        windows = [(int(a),int(b)) for a,b in re.findall(
                            r'WINDOW 1 from=(\d+) to=(\d+)',s)]
                        assert len(windows)==4 and s.count('cc='+cc)==4, f
                        duration = max(b for a,b in windows)-min(a for a,b in windows)
                    else:
                        assert 'rate 270Mbit seed '+str(seed) in s, f
                        duration = sum(t for _,t,_ in seg)
                    speed = (300 if mode=='video' else 250)*1e6/duration
                    slow = min(62.5e6/(b-a) for a,b in windows) if mode=='multi' else 0
                    values = (speed,seg[-1][2]/1000,max(x[0] for x in seg)/1000,
                              seg[3][1]/1000 if mode=='video' else 0,slow)
                    if '--detail' in sys.argv:
                        print(batch,f.stem,*(round(v,2) for v in values))
                    rows[line,alg,mode].append(values)

print("line alg n(bulk,multi,video) single multi slowest video stall_ms worst_gap_ms seek_ms")
for line in ('ordinary','poor'):
    for alg in modules:
        groups = [rows[line,alg,m] for m in ('bulk','multi','video')]
        n = tuple(map(len,groups))
        if '--partial' not in sys.argv:
            assert n == ((3,3,3) if line=='ordinary' else (4,4,4))
        if not all(groups):
            continue
        bulk,multi,v = groups
        print(line,alg,n,*(round(mean(x[i] for x in g),2)
                          for g,i in [(bulk,0),(multi,0),(multi,4),(v,0)]),
              round(mean(x[1] for x in v)),round(max(x[2] for x in v)),
              round(mean(x[3] for x in v)))
    if '--partial' in sys.argv:
        continue
    for mode,col in [('bulk',0),('multi',0),('video',0),('video',1)]:
        for base in ('v22','lean','bbr'):
            pairs = zip(rows[line,'sack',mode],rows[line,base,mode])
            diff = [(a[col]-b[col])*(-1 if col else 1) for a,b in pairs]
            print(line,'stall' if col else mode,'vs',base,'W/T/L',
                  sum(x>0 for x in diff),diff.count(0),sum(x<0 for x in diff))

if '--detail' in sys.argv:
    for group,rr in sorted(timeouts.items()):
        print('RTO',*group,'per flow',*rr)
