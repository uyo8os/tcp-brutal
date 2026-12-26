"""Summarize the single-guest follow-up without pooling it with the main runs."""
from pathlib import Path
from statistics import median
import sys

text = Path(sys.argv[1]).read_text()
assert 'COMPLETE' in text and not any(s in text for s in ['BUG:', 'WARNING:', 'Oops:', 'panic','Call Trace:'])
raw = {}
for line in text.splitlines():
    if line.startswith("FLOW "):
        _, alg, rate, profile, seed, idx, *rest = line.split()
        assert (rate, profile, idx) == ('1000', 'random', '1')
        values = dict(kv.split('=') for kv in rest)
        assert values['ver'] == {'base':'20002', 'off':'20004'}[alg]
        assert (alg, seed) not in raw
        raw[alg,seed] = (int(values['bytes']) / 750000, int(values['gap']) / 1000, int(values['rtt95']) / 1000)
assert len(raw)==12
print('| Seed | v2.0.2 Mbps | v2.0.4 default Mbps | Change | Base gap ms | Default gap ms | Base p95 ms | Default p95 ms |')
print('|---|---:|---:|---:|---:|---:|---:|---:|')
for seed in ('404','505','606','707','808','909','Median'):
    def row(alg):
        if seed != 'Median':
            return raw[alg,seed]
        return tuple(map(median, zip(*(v for (a,s),v in raw.items() if a==alg))))
    a,b=row("base"),row("off")
    print(f'| {seed} | {a[0]:.2f} | {b[0]:.2f} | {b[0]/a[0]-1:+.1%} | {a[1]:.1f} | {b[1]:.1f} | {a[2]:.1f} | {b[2]:.1f} |')
