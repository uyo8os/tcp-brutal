"""Regression checks on captured, validated trials. Only mutate temporary text."""
from pathlib import Path
import runpy
import tempfile

root = Path(__file__).resolve().parent
read = runpy.run_path(str(root / "focus-report.py"))["read"]
raw = (root / "focus/guardrandom10.txt").read_text()
tokens = ["COMPLETE", "TIMING 3 36", "RACK 1", "ver=2000a", "gap_at=", "bins=", "TRACE ",
          "RETRY ", "DETAIL ", "TIMER ", "DUAL ", "ARMED ", "REPAIR ", "PRESSURE s 0",
          "PRESSURE r 0", "loss 5%", "rate 1Gbit", "seed 2233", "START guard 1000"]
with tempfile.TemporaryDirectory() as tmp:
    p = Path(tmp)/"trial"
    p.write_text(raw)
    assert len(list(read(p, "random", False, "guard"))) == 5
    for key in tokens + ["BUG:", "panic"]:
        if key in tokens:
            assert key in raw, key
            damaged = raw.replace(key, "BROKEN", 1)
        else:
            damaged = raw + "\n" + key
        p.write_text(damaged)
        try:
            list(read(p, "random", False, "guard"))
        except (ValueError, KeyError, IndexError):
            continue
        raise AssertionError(key)
print("21 invalid log variants rejected")
