from pathlib import Path
import re

print('trial,Mbps,start_ms,max_ms,idle_ms,stall_ms')
for path in sorted(Path(__file__).with_name('logs').glob('*.log')):
    s = path.read_text()
    assert 'COMPLETE' in s
    if '-fixed-' in path.name:
        print('#',path.stem, re.findall(r'delivery_ms=(\d+)',s))
        continue
    seg = re.findall(r'^SEG .*idle=(\d+) total=(\d+)',s,re.M)
    assert len(seg)==6
    idle,total = [sum(map(int,col)) for col in zip(*seg)]
    start,peak,stall = map(int,re.search(r'VIDEO start=(\d+) max=(\d+) events=\d+ stall=(\d+)',s).groups())
    print(f'{path.stem},{300000000/total:.2f},{start/1000:.0f},{peak/1000:.0f},{idle/1000:.0f},{stall/1000:.0f}')
