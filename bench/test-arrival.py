"""Exercise sequence wrap, packet attribution and incomplete captures."""
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parent
api = runpy.run_path(str(root/"arrival-report.py"))
contains = api["contains"]
assert contains(0xfffffffc, 2, 0)
assert contains(0xfffffffc, 2, 0xfffffffc)
assert not contains(0xfffffffc, 2, 2)
assert not contains(0xfffffffc, 2, 0xfffffffb)

def check_copy(prev, native, point):
    e = [("T",1,100,123,456,2,0),("C",1,200,123,456,point,40),
         ("R",1,native,123,456,456,373),("D",1,310,123,456,456,0)]
    t = dict(EV=e,LOG=(4,0),PACKETS={1:(100,20,400)},READS={1:(10,380)},
             READ={(1,'C',200,123):(40,prev,250,373)} if point==123 else {},
             FLOW={1:dict(start=50,bytes=340)})
    c,d = api["packets"](dict(profile="main",seconds=40),t,1,[{"flow":1}],dict(copies=1))
    assert d[0]["covers_copy"] == 1
    return c[0]["status"]

assert check_copy(80,300,123)=="read_first"
assert check_copy(80,220,123)=="ambiguous"
assert check_copy(210,300,123)=="busy"
assert check_copy(80,300,456)=="duplicate"
assert check_copy(80,300,100)=="ahead"

raw = (root/"arrival/doublerandom11.txt").read_text()
with TemporaryDirectory() as tmp:
    p=Path(tmp)/"trial"
    p.write_text(raw)
    assert len(list(api["read"](p,"random","double")))==9
    for token in ["COMPLETE","PLAN 1000","RACK 1","ver=2000b","INJECTION 1","LOG ","EV T ","EV C ",
                  "START defer","READS ","FLOW ","TRACE ","bins=","PACKETS ","PRESSURE r 0","seed 3187"]:
        assert token in raw,token
        p.write_text(raw.replace(token,"BROKEN",1))
        try:
            list(api["read"](p,"random","double"))
        except (ValueError,KeyError,IndexError):
            continue
        raise AssertionError(token)
print("packet attribution, wrap and 16 damaged log tests passed")

if (root/"backoff/doublerandom12.txt").exists():
    raw = (root/"backoff/doublerandom12.txt").read_text()
    with TemporaryDirectory() as tmp:
        p=Path(tmp)/"trial"
        p.write_text(raw)
        assert len(list(api["read"](p,"random","double",True)))==9
        for token in ["BUDGET adaptive","STREAK 2","ver=2000c","START adaptive",
                      "INJECTION 1","LOG ","DETAIL adaptive","seed 7237"]:
            assert token in raw
            p.write_text(raw.replace(token,"BROKEN",1))
            try:
                list(api["read"](p,"random","double",True))
            except (ValueError,KeyError,IndexError):
                continue
            raise AssertionError(token)
    print("v10 metadata and counter validation passed")

if (root/"urgent/doublerandom13.txt").exists():
    raw = (root/"urgent/doublerandom13.txt").read_text()
    with TemporaryDirectory() as tmp:
        p=Path(tmp)/"trial"
        p.write_text(raw)
        assert len(list(api["read"](p,"random","double",True,True)))==42
        for token in ["URGENT urgent","BUDGET adaptive","STREAK 2","ver=2000d","START adaptive",
                      "INJECTION 1","LOG ","DETAIL adaptive","seed 9001"]:
            assert token in raw
            p.write_text(raw.replace(token,"BROKEN",1))
            try:
                list(api["read"](p,"random","double",True,True))
            except (ValueError,KeyError,IndexError):
                continue
            raise AssertionError(token)
    print("v11 metadata and counter validation passed")

if (root/"guard/doublerandom14.txt").exists():
    raw = (root/"guard/doublerandom14.txt").read_text()
    with TemporaryDirectory() as tmp:
        p=Path(tmp)/"trial"
        p.write_text(raw)
        assert len(list(api["read"](p,"random","double",True,True,True)))==45
        for token in ["URGENT guarded","BUDGET adaptive","DECISIONS guarded","first_retry=","STREAK 2","ver=2000e","START adaptive",
                      "INJECTION 1","LOG ","DETAIL adaptive","seed 10009"]:
            assert token in raw
            p.write_text(raw.replace(token,"BROKEN",1))
            try:
                list(api["read"](p,"random","double",True,True,True))
            except (ValueError,KeyError,IndexError):
                continue
            raise AssertionError(token)
    print("v12 metadata and counter validation passed")
