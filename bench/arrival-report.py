"""Validate the v9 guests and join receiver gaps to native tracepoint samples."""
from pathlib import Path
from statistics import median, mean, pstdev
import csv
import sys

MAIN = ("random", "burst", "multi")
SEEDS = [3187, 4001, 4211, 4481]
LONG = [4603, 4813, 4987]
VERSIONS = dict(bbr="0", base="20002", first="20003", off="20004", third="20005",
                fourth="20006", fifth="20007", sixth="20008", timer="20008", seventh="20009",
                defer="2000a", ninth="2000b", rescue="2000b")
TRACE = "samples peak raised rises native head repeats failures dsack_full since span una steps sack_count retries last_tx rack_us rack_seq".split()
RETRY = "tx_us tx_rack_us tx_seq tx_rack_seq tx_steps tx_dsack tx_rto".split()
STATS = dict(DUAL="blocked sent_head rack_skip watch_skip", TIMER="stalls rescue probes",
             DETAIL="head_tx replaced deferred ack_after dsack_after", REPAIR="copies", ARMED="armed")


def check(ok, where):
    if not ok:
        raise ValueError(where)


def decode(line, keys, values):
    check(len(keys) == len(values), line)
    data = dict(zip(keys, map(int, values)))
    check(min(data.values()) >= 0, line)
    return data


def contains(left, right, seq):
    return ((seq-left) & 0xffffffff) < ((right-left) & 0xffffffff)


TRIPLE = [13577794,214713301,274135289,654746499,5916135,469352068,1247884329,622245299,515801163,794762075,1243032853,808076942,1469729852,1879725843]
HOLD = [5003,5167,5279,5437,5563,5711,5843,5987,6121,6271,6397,6521,6661,6803,6947,7103]


def assignment(seed, events, streak):
    # Same 32-bit split as the isolated test hook. Reconstruct before
    # excluding warm-up, so exclusions cannot alter the next assignment.
    mask = 0xffffffff
    for kind,i,t,a,b,attempt,z in events:
        if kind not in ("T","W") or attempt != streak:
            continue
        if not any(k=="X" and j==i and x==a and p==streak and 0<=t-r<2000000
                   for k,j,r,x,y,p,q in events):
            continue
        seed ^= (seed<<13)&mask
        seed ^= seed>>17
        seed ^= (seed<<5)&mask
        check((kind=="W")==bool(seed&1),(seed,kind,t))
        yield kind,i,t,a,b


def wait_times(trial,tag):
    rows=[]
    streak = 3 if tag['profile']=='triple' else 2
    for kind,i,t,a,b in assignment(tag["seed"],trial["EV"],streak):
        start=trial["FLOW"][i]["start"]
        end=start+tag["seconds"]*1000000
        if not start<=t<=end-1000000:
            continue
        observations=[(when,k,u,prev) for (j,k,u,x),(offset,prev,when,total) in trial["READ"].items()
                      if j==i and x==a and u>=t and u-t<=2000000]
        when,k,u,prev=min(observations) if observations else (None,None,None,None)
        # A missing match does not establish a timeout. Report it and
        # include a conservative fixed 1 s cost in the capped comparison.
        rows.append(dict(streak=streak,seed=tag['seed'],group='hold' if kind=='W' else 'send',seq=a,end=b,
                         decision=t,arrived=u,source=k,read=when,previous=prev,
                         wait_ms=(when-t)/1000 if when else None,
                         capped_ms=min(1000000,when-t if when else 1000000)/1000))
    return rows


def packets(tag, trial, n, flows, out):
    streak = 3 if tag['profile'] in ('three','triple') else 2
    events = trial["EV"]
    check(trial["LOG"] == (len(events),0), tag)
    check(len(trial["PACKETS"]) == len(trial["READS"]) == n, tag)
    copies = []
    ranges = []
    for f in flows:
        i = f["flow"]
        pk, lo, hi = trial["PACKETS"][i]
        reads, size = trial["READS"][i]
        d = trial["FLOW"][i]
        check(pk and lo <= hi and 0 < reads <= 1048576 and size >= d["bytes"],f)
        f.update(rx_packets=pk, first_rx=lo, last_rx=hi, reads=reads)
        e = sorted((t,k,a,b,p,z) for k,j,t,a,b,p,z in events if j==i)
        drops = [(t,a,p) for t,k,a,b,p,z in e if k=='X']
        check(tag['profile'] in ('double','hold','triple','three') or not drops, tag)
        f['lost_pairs'] = sum(p==streak for t,a,p in drops)
        tx = [(t,a,b,p) for t,k,a,b,p,z in e if k=='T']
        arrivals = [(t,a,b,p,z) for t,k,a,b,p,z in e if k=='C']
        dsacks = [(t,a,b,p,z) for t,k,a,b,p,z in e if k=='D']
        natives = [(t,a,b,p,z) for t,k,a,b,p,z in e if k=='R']
        for t,a,b,p,z in dsacks:
            check(0 < (b-a)%2**32 < 2**31 and z in (0,1),(tag,a,b))
            overlaps=[r for r,x,y,h,o in arrivals if r<=t and t-r<2000000
                      and (contains(a,b,x) or contains(x,y,a))]
            native=[r for r,x,y,h,o in natives if r<=t and t-r<2000000
                    and (contains(a,b,x) or contains(x,y,a))]
            ranges.append(dict(**tag,flow=i,at=t,seq=a,end=b,ack=p,contained=z,
                               measured=int(d['start']<=t<d['start']+tag['seconds']*1000000),
                               covers_copy=int(bool(overlaps)),copy_rx=max(overlaps,default=None),
                               repeat_rx=max(native,default=None)))
        f['wire_dsacks'] = len(dsacks)
        f['arrivals'] = len(arrivals)
        f['copies'] = len(tx)
        f['reads_after_copy'] = 0
        f['native_reads'] = 0
        for t,k,a,b,p,z in e:
            if k not in ('C','R'):
                continue
            rec = trial['READ'].get((i,k,t,a))
            if rec:
                offset, prev, when, total = rec
                check(a == p and offset==z and total>offset and prev<=when and when>=t,(tag,rec,t))
                if k=='R':
                    f['native_reads'] += 1
        for t,a,b,p in tx:
            row = dict(**tag,flow=i,tx=t,seq=a,end=b,attempt=p,
                       paired_loss=int(any(x==a and j==streak and 0<=t-u<2000000 for u,x,j in drops)),
                       status="unseen", rx=None, rcv_nxt=None, offset=None, read=None, gap=None,
                       dsack=None, native_rx=None, lead=None)
            candidates = [v for v in arrivals if v[1:3]==(a,b) and v[0]>=t]
            if candidates:
                u,_,_,nxt,z = candidates[0]
                arrivals.remove(candidates[0])
                row.update(rx=u, rcv_nxt=nxt, offset=z)
                row['dsack'] = next((r for r,x,y,_,_ in dsacks if 0<=r-u<2000000 and (contains(x,y,a) or contains(a,b,x))),None)
                row['status'] = "duplicate" if ((nxt-a)&0xffffffff) < 2**31 else "ahead"
                if a == nxt:
                    row['status'] = "at_head"
                    rec = trial['READ'].get((i,'C',u,a))
                    if rec:
                        offset,prev,when,total=rec
                        # Exclude a competing arrival before the read. A copy
                        # processed in warm-up isn't a measured delivery.
                        rival=next((r for r,x,y,_,_ in natives if r>=u and contains(x,y,a)),None)
                        row.update(read=when, gap=when-prev if prev else None, native_rx=rival)
                        if rival:
                            row['lead']=rival-when
                        if not d['start']<=u<=when<d['start']+tag['seconds']*1000000:
                            row['status']="outside"
                        elif rival and rival<=when:
                            row['status']="ambiguous"
                        elif not prev or prev>=u:
                            row['status']="busy"
                        else:
                            row['status']="read_first"
                            f['reads_after_copy']+=1
            copies.append(row)
        check(not arrivals, (tag,i,arrivals))
    for k in ('wire_dsacks','lost_pairs','reads_after_copy','native_reads','arrivals'):
        out[k]=sum(f[k] for f in flows)
    check(len(copies)+sum(e[0]=="W" for e in events)==out['copies'],(tag,len(copies),out['copies']))
    out['duplicate']=sum(r['status']=='duplicate' for r in copies)
    out['dsack_copy']=sum(r['dsack'] is not None for r in copies)
    out['paired_reads']=sum(r['paired_loss'] and r['status']=='read_first' for r in copies)
    return copies,ranges

V10 = {k:v for k,v in VERSIONS.items() if k!="ninth"}
V10.update(tenth="2000c",adaptive="2000c")
V10_STATS = dict(STATS,BUDGET="sparse_skips backoff_skips early_acks retreats relaxations")


V11 = {k:v for k,v in V10.items() if k not in ("sixth", "tenth")}
V11.update(eleventh="2000d", urgent="2000d")


V12 = {k:v for k,v in V11.items() if k!="eleventh"}
V12.update(twelfth="2000e", guarded="2000e")
CUT = ("datacut","ackcut")


def read(path, mode, profile, tenth=False, urgent=False, guarded=False):
    urgent = urgent or guarded
    tenth = tenth or urgent
    versions = V10 if tenth else VERSIONS
    stats = V10_STATS if tenth else STATS
    seconds = 60 if profile in ("long","hold","triple") else 40
    seeds = LONG if profile == "long" else SEEDS
    ccs = ["rescue", "defer"] if profile == "long" else list(VERSIONS)
    if profile == "double":
        ccs, seeds = ["defer","rescue","ninth"], SEEDS[:3]
    if profile in ("hold","triple"):
        ccs,seeds=["rescue"], TRIPLE if profile=="triple" else HOLD
    n = 16 if mode == "multi" else 1
    if tenth:
        n = 24 if mode=="multi" else 1
        if profile in ("hold","triple"):
            ccs=["adaptive"]
        else:
            seeds=[7237,7411,7621,7879]
            ccs=list(versions)
            if profile=="long":
                seeds,ccs=[8011,8231,8363],["rescue","adaptive"]
            elif profile in ("double","three"):
                seeds,ccs=seeds[:3],["adaptive","rescue","tenth"]
    if urgent:
        versions = V11
        stats = dict(V10_STATS, URGENT="emergencies")
        n = 32 if mode=="multi" else 1
        seconds = 90 if profile in ("long","extra","hold","triple") else 60
        seeds,ccs = [9001,9137,9277],list(versions)
        if profile=="long":
            seeds,ccs = [9413,9539],["rescue","adaptive","urgent"]
        if profile=="extra":
            seeds,ccs = [9767,9871,9949],["rescue","adaptive","urgent"]
        if profile in ("hold","triple"):
            seeds,ccs = HOLD[:6],["urgent"]
    if guarded:
        versions = V12
        n = 48 if mode=="multi" else 1
        seconds = 90 if profile in ("long","hold","triple") else 60
        seeds,ccs = [10009,10211,9277],list(versions)
        if profile in ("long","cut"):
            seeds,ccs = [10711,10903,11057],["adaptive","urgent","guarded"]
            if profile=="cut":
                seconds,seeds = 26,[10301,10457,10631]
        if profile in ("hold","triple"):
            seeds,ccs = HOLD[:9],["guarded"]
        if profile=="verify":
            seconds,seeds,ccs=26,[10301,10457,10631,10891,11093,11213],["guarded"]
    text = path.read_text()
    lines = text.splitlines()
    if tenth:
        check(lines.count("STREAK "+("3" if profile in ("three","triple") else "2"))==len(seeds),path)
    for bad in ("BUG:", "WARNING:", "Oops:", "panic", "Call Trace:", "Out of memory", "RTNETLINK", "failed"):
        check(bad not in text, (path, bad))
    for token in ("COMPLETE", "RACK 1", "INJECTION "+str(int(profile in ("double","hold","triple","three"))), f"TIMING 3 {seconds}", f"PLAN 1000 1500 {mode} " + " ".join(map(str, seeds))):
        check(lines.count(token) == 1, (path, token))
    trials = {}
    trial = None
    for line in lines:
        a = line.split()
        if not a:
            continue
        k = a[0]
        if k == "START":
            _, cc, rate, test, seed = a
            key = (cc, int(seed))
            check(rate == "1000" and test == mode and key not in trials, line)
            trials[key] = trial = {"FLOW": {}, "TRACE": {}, "RETRY": {}, "EV": [], "READ": {}, "READS": {}, "PACKETS": {}}
        elif trial is None:
            continue
        elif k in ("FLOW", "TRACE", "RETRY"):
            if k == "FLOW":
                check(a[1:5] == [cc, rate, test, seed], line)
                f = int(a[5])
                vals = dict(x.split("=") for x in a[6:])
                check(vals.pop("ver") == versions[cc], line)
                bins = list(map(int, vals.pop("bins").split(",")))
                data = {key: int(v) for key, v in vals.items()}
                check(len(bins) == seconds and min(bins) >= 0 and sum(bins) == data["bytes"], line)
                check(data["rb"] == 131072 and seconds*10 <= data["samples"] <= seconds*20+1, line)
                check(data["start"] <= data["gap_at"] <= data["start"] + seconds*1000000 - data["gap"], line)
                check(data["gap"] <= seconds*1000000 and data["stall_us"] <= seconds*1000000, line)
                check(data["rtt95"] >= data["rtt50"] > 0, line)
                check(0 <= data["longsec"] <= data["halfsec"] <= data["pauses"], line)
                check((data["gap"] >= 500000) == bool(data["halfsec"]), line)
                check((data["gap"] >= 1000000) == bool(data["longsec"]), line)
                data["bins"] = bins
            else:
                f = int(a[1])
                data = decode(line, TRACE if k == "TRACE" else RETRY, a[2:])
            check(1 <= f <= n and f not in trial[k], line)
            trial[k][f] = data
        elif k == "LOG":
            check(k not in trial,line)
            trial[k]=tuple(map(int,a[1:]))
        elif k == "EV":
            check((a[1] in ("T","N","X","C","R","D") or (profile in ("hold","triple") and a[1]=="W")) and len(a)==8 and 1<=int(a[2])<=n,line)
            trial[k].append((a[1],*map(int,a[2:])))
        elif k == "READ":
            event=(int(a[1]),a[2],int(a[3]),int(a[4]))
            check(event not in trial[k] and len(a)==9,line)
            trial[k][event]=tuple(map(int,a[5:]))
        elif k in ("PACKETS","READS"):
            f=int(a[1])
            check(f not in trial[k] and 1<=f<=n,line)
            trial[k][f]=tuple(map(int,a[2:]))
        elif k == "PRESSURE":
            check(a[1] in ("s", "r") and a[1] not in trial and a[2] == "0", line)
            trial[a[1]] = True
        elif guarded and k in ("CUT","RESTORE"):
            check(profile in ("cut","verify") and k not in trial and a[1]==("left" if mode=="ackcut" else "right"),line)
            trial[k]=int(a[2])
        elif guarded and k=="DECISIONS":
            check(cc in ("twelfth","guarded") and a[1:3]==[cc,seed] and k not in trial,line)
            trial[k]={key:int(value) for key,value in (z.split("=") for z in a[3:])}
            check(len(trial[k])==len(a)-3 and min(trial[k].values())>=0,line)
        elif guarded and k=="AUDIT":
            # Older guests re-read the same kernel log in the off control.
            if cc=="twelfth":
                check(a in trials[("guarded",int(seed))].get("AUDIT",[]),line)
                continue
            check(len(a)==9 and a[1]==seed and cc=="guarded" and a[-1] in trial["DECISIONS"],line)
            check((9021<=int(a[3])<9021+n or (a[3]=="0" and a[-1]=="closed")) and int(a[4])>0,line)
            trial.setdefault(k,[]).append(a)
        elif k == "qdisc":
            loss = "gemodel p 1% r 9%" if mode == "burst" else "loss 5%"
            if profile in ("cut","verify") and "loss 100%" in line:
                check("CUT" in trial and "RESTORE" not in trial and "netem" in line,line)
                trial["blackout"]=True
                continue
            check(all(t in line for t in ("netem", "delay 100ms", "rate 1Gbit", "seed "+seed)),line)
            check(profile in ("cut","verify") or loss in line,line)
            check(k not in trial, line)
            trial[k] = True
        elif k in stats:
            expect = [cc, rate, test, seed] if k in ("REPAIR", "ARMED") else [cc, seed]
            check(a[1:1+len(expect)] == expect and k not in trial, line)
            trial[k] = decode(line, stats[k].split(), a[1+len(expect):])
    expected={(c,s) for c in ccs for s in seeds}
    if profile=="verify":
        expected.update((c,s) for c in ("adaptive","urgent") for s in seeds[:3])
    check(set(trials)==expected,path)
    for (cc, seed), t in trials.items():
        tag = dict(profile=profile,mode=mode, seconds=seconds, cc=cc, seed=seed)
        check(all(k in t for k in ("s", "r", "qdisc")), tag)
        check(len(t["FLOW"]) == len(t["TRACE"]) == n, tag)
        for k, start in (("REPAIR","off"), ("ARMED","fourth"), ("TIMER","sixth"), ("DUAL","seventh"), ("DETAIL","defer")):
            if urgent and start=="sixth": start="timer"
            if list(versions).index(cc) >= list(versions).index(start):
                check(k in t, (tag,k))
        check(("BUDGET" in t)==(cc in ("tenth","adaptive","urgent","eleventh","twelfth","guarded")),tag)
        check(("URGENT" in t)==(cc in ("urgent","eleventh","twelfth","guarded")),tag)
        counters = {k: 0 for col in stats.values() for k in col.split()}
        for k in stats:
            counters.update(t.get(k, {}))
        c = counters
        check(not c["watch_skip"] and c.get("emergencies",0) <= c["sent_head"] <= c["blocked"] + c.get("emergencies",0),tag)
        check(c["rescue"] + c["sent_head"] <= c["copies"] <= c["armed"], tag)
        check(max(c["ack_after"], c["dsack_after"]) <= c["sent_head"], tag)
        check(cc in ("timer","defer","rescue","adaptive","urgent","guarded") or not any(c.values()), tag)
        if guarded:
            check(("DECISIONS" in t)==(cc in ("twelfth","guarded")),tag)
            if "DECISIONS" in t:
                q=t["DECISIONS"]
                check(q["sent"]==c["copies"] and q["probe_sent"]==c["probes"] and q["replaced"]==c["replaced"],tag)
                terminal=sum(v for k,v in q.items() if not k.endswith("_wait") and k!="probe_sent")
                check(terminal==c["head_tx"],(tag,terminal,c["head_tx"]))
                check(all(sum(a[-1]==k for a in t.get("AUDIT",[]))<=v for k,v in q.items()),tag)
            if profile in ("cut","verify"):
                check(t["blackout"] and 8000000<=t["RESTORE"]-t["CUT"]<9500000,tag)
        flows = []
        for i,d in t["FLOW"].items():
            r = t["TRACE"][i]
            check(0 < r["samples"] and 1 <= r["peak"] and r["rises"] <= r["raised"] <= r["samples"], tag)
            check(r["repeats"] <= r["head"] <= r["native"] and bool(r["head"]) == (i in t["RETRY"]), tag)
            # tcp_probe samples the current TCP state, not an ACK commit event.
            # Overlap is temporal evidence only, even if it covers the entire gap.
            overlap = max(0, min(d["gap_at"]+d["gap"],r["since"]+r["span"]) - max(d["gap_at"],r["since"]))
            flows.append(dict(**tag, flow=i, gap_at=d["gap_at"], gap_us=d["gap"], overlap_us=overlap,
                              dsack=d["dsack"], rto=d["rto"], retrans=d["retrans"], **r, **t["RETRY"].get(i, {})))
        rows = list(t["FLOW"].values())
        speeds = [sum(b)/125000 for b in zip(*(d["bins"] for d in rows))]
        check(mean(speeds)>0 or all(d["gap"]==seconds*1000000 for d in rows),tag)
        out = dict(**tag, Mbps=mean(speeds), cv=100*pstdev(speeds)/mean(speeds) if mean(speeds) else None,
                   p10=sorted(speeds)[(seconds+9)//10-1], slowest=min(d["bytes"] for d in rows)/125000/seconds,
                   gap=max(d["gap"] for d in rows)/1000, stalled=max(d["stall_us"] for d in rows)/1000,
                   peak=max(f["peak"] for f in flows), **counters)
        for k in ("dsack","rto","retrans","halfsec","longsec"):
            out[k] = sum(d[k] for d in rows)
        for k in ("native","head","repeats","rises","failures"):
            out[k] = sum(f[k] for f in flows)
        if guarded:
            if profile in ("cut","verify"):
                out["blackout_ms"]=(t["RESTORE"]-t["CUT"])/1000
                out["post_restore_ms"]=(rows[0]["gap_at"]+rows[0]["gap"]-t["RESTORE"])/1000
                check(rows[0]["gap_at"]<=t["RESTORE"] and out["post_restore_ms"]>=0,tag)
            if "DECISIONS" in t:
                out.update({"why_"+k:v for k,v in t["DECISIONS"].items()})
        copies,ranges=packets(tag,t,n,flows,out)
        if profile in ("hold","triple"):
            yield wait_times(t,tag)
        else:
            yield out, flows, copies, ranges


def write_csv(path, rows):
    with path.open("w", newline="") as h:
        w = csv.DictWriter(h, list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
        w.writeheader()
        w.writerows([{k: round(v,4) if isinstance(v,float) else v for k,v in r.items()} for r in rows])


def decision_rows(path, profile, mode):
    # IDs are per module load. Repeated waits need not be terminal.
    for block in path.read_text().split("START ")[1:]:
        lines=block.splitlines()
        cc,rate,scenario,seed=lines[0].split()
        if cc!="guarded":
            continue
        finished=set()
        for line in lines:
            if not line.startswith("AUDIT "):
                continue
            _,run,ts,port,num,seq,count,rto,reason=line.split()
            terminal=int(not reason.endswith("_wait") and reason!="probe_sent")
            check(run==seed and mode==scenario and num not in finished,line)
            if terminal:
                finished.add(num)
            yield dict(profile=profile,mode=mode,seed=int(seed),flow=int(port)-9020 if int(port) else None,
                       candidate=int(num),seq=int(seq),us=int(ts),depth=int(count),rto=int(rto),
                       reason=reason,terminal=terminal)


def report(root, tenth=False, urgent=False, guarded=False):
    urgent=urgent or guarded
    tenth = tenth or urgent
    alg="adaptive" if tenth else "rescue"
    suffix="12.txt" if tenth else "11.txt"
    if urgent: alg,suffix="urgent","13.txt"
    if guarded: alg,suffix="guarded","14.txt"
    runs, flows, copies, ranges = [], [], [], []
    notes = ["# Linux TCP, 1000 Mbps, RTT 200 ms, 3 s warm-up", "",
             "Medians for Mbps, CV (%), p10, slowest flow, max gap and stalled time (ms), peak RACK steps.",
             "Counts are totals. Events include warm-up unless filtered for application delivery.",
             "[Methods and caveats](../GUARD.zh.md)" if guarded else "[Methods and caveats](../URGENT.zh.md)" if urgent else "[Methods and caveats](../BACKOFF.zh.md)" if tenth else "[Methods and caveats](../ARRIVAL.zh.md)"]
    profiles = ("main","long","double","three") if tenth else ("main","long","double")
    if guarded: profiles+=("cut",)
    elif urgent: profiles+=("extra",)
    audit=[]
    for profile in profiles:
        for mode in CUT if profile=="cut" else MAIN if profile not in ("double","three","extra") else ("random",):
            data={}
            path=root/(("triple" if profile=="three" else profile)+mode+suffix)
            if guarded:
                audit.extend(decision_rows(path,profile,mode))
            for r,fs,cs,ds in read(path, mode, profile,tenth,urgent,guarded):
                runs.append(r)
                flows.extend(fs)
                copies.extend(cs)
                ranges.extend(ds)
                data.setdefault(r["cc"],{})[r["seed"]] = r
            notes += ["", f"## {profile} {mode}, {r['seconds']} s", ""]
            med = "Mbps cv p10 slowest gap stalled peak".split()
            for keys in (med+"halfsec longsec dsack rto".split(),
                         "native head repeats rises blocked armed copies arrivals duplicate dsack_copy reads_after_copy lost_pairs paired_reads".split() + ("sparse_skips backoff_skips early_acks retreats relaxations".split() if tenth else []) + (["emergencies"] if urgent else [])):
                notes.extend(["| cc | "+" | ".join(keys)+" |","|---|"+"---:|"*len(keys)])
                for cc in (V12 if guarded else V11 if urgent else V10 if tenth else VERSIONS):
                    if cc not in data:
                        continue
                    vals = []
                    for k in keys:
                        col = [r[k] for r in data[cc].values()]
                        vals.append("–" if None in col else f"{median(col):.2f}" if k in med else str(sum(col)))
                    notes.append(f"| {cc} | "+" | ".join(vals)+" |")
                notes.append("")
            notes.extend([f"| {alg} vs | higher Mbps | lower CV | shorter gap | fewer 1 s gaps | fewer DSACK | lower peak |",
                          "|---|---:|---:|---:|---:|---:|---:|"])
            for cc in ("twelfth","urgent","adaptive","eleventh","rescue","defer","tenth","ninth","timer","sixth"):
                if cc==alg: continue
                if cc in data:
                    pairs = [(v,data[cc][s]) for s,v in data[alg].items()]
                    wins = [sum(x[k]>y[k] if k=="Mbps" else x[k]<y[k] for x,y in pairs if x[k] is not None and y[k] is not None)
                            for k in ("Mbps","cv","gap","longsec","dsack","peak")]
                    notes.append(f"| {cc} | "+" | ".join(f"{w}/{len(pairs)}" for w in wins)+" |")
    check((len(runs),len(flows))==((270,2808) if guarded else (237,1725) if urgent else (204,1630) if tenth else (183,1053)),(len(runs),len(flows)))
    churn=(root/("churn"+suffix)).read_text().splitlines()
    check(churn.count("PASS pairs=128 switches=512 verified=64")==10 and churn.count("0")==10
          and churn.count("UNLOADED 10")==1 and "COMPLETE" in churn,"churn")
    decisions=[]
    for profile in ("hold","triple"):
        prefix=("hold2random" if profile=="hold" else "hold3random") if tenth else profile
        if guarded:
            audit.extend(decision_rows(root/(prefix+suffix),profile,"random"))
        data=[r for batch in read(root/(prefix+suffix),"random",profile,tenth,urgent,guarded) for r in batch]
        decisions.extend(data)
        notes += ["", f"## Randomized backup withholding, {90 if urgent else 60} s, {profile}", "",
                  "First matching application read after the decision. Missing matches get 1000 ms in the capped mean.",
                  "", "| group | decisions | missing | read via copy | median ms (matched) | capped mean ms |",
                  "|---|---:|---:|---:|---:|---:|"]
        for group in ("hold","send"):
            r=[v for v in data if v["group"]==group]
            w=[v["wait_ms"] for v in r if v["read"]]
            observed=f"{median(w):.2f}" if w else "–"
            capped=f"{mean(v['capped_ms'] for v in r):.2f}" if r else "–"
            notes.append(f"| {group} | {len(r)} | {len(r)-len(w)} | {sum(v['source']=='C' for v in r)} | "
                         f"{observed} | {capped} |")
    if guarded:
        extra=[]
        for mode in CUT:
            path=root/("verify"+mode+suffix)
            extra.extend(r for r,*_ in read(path,mode,"verify",guarded=True))
            audit.extend(decision_rows(path,"verify",mode))
        write_csv(root/"confirmation.csv",extra)
        write_csv(root/"decisions.csv",audit)
    write_csv(root/"holdout.csv",decisions)
    for name,rows in (("runs",runs),("flows",flows),("copies",copies),("dsack",ranges)):
        write_csv(root/(name+".csv"),rows)
    (root/"summary.md").write_text("\n".join(notes)+"\n")


if __name__ == "__main__":
    report(Path(sys.argv[1]), "--v10" in sys.argv[2:], "--v11" in sys.argv[2:], "--v12" in sys.argv[2:])
