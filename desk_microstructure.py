"""Read-only KTB desk research on existing RTD snapshot CSVs (no orders)."""
from __future__ import annotations

import argparse
import csv
import json
import math
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, pstdev

KST = timezone(timedelta(hours=9))
TENORS = ("3y", "10y")
WEIGHTS = (1., .7, .5, .3, .2)


def stamp(row):
    t = datetime.fromisoformat(str(row["timestamp_utc"]))
    if t.tzinfo is None:
        raise ValueError("timezone required")
    return t.astimezone(KST)


def number(x, minimum=0.):
    if isinstance(x, bool):
        raise ValueError("boolean")
    v = float(x)
    if not math.isfinite(v) or v < minimum:
        raise ValueError("invalid numeric value")
    return v


def book(row, tenor):
    sides = []
    for side in ("bid", "ask"):
        levels = [(number(row[f"{tenor}_{side}{i}_price"], 0.000001),
                   number(row[f"{tenor}_{side}{i}_qty"])) for i in range(1, 6)]
        prices = [p for p, q in levels]
        if not all((a > b if side == "bid" else a < b) for a, b in zip(prices, prices[1:])):
            raise ValueError("unordered or duplicate price levels")
        if levels[0][1] <= 0:
            raise ValueError("empty best quote")
        sides.append(levels)
    bid, ask = sides
    if bid[0][0] >= ask[0][0]:
        raise ValueError("crossed/locked book")
    return bid, ask


def ratio(a, b):
    return (a-b)/(a+b) if a+b else None


def ofi(old, new):
    """Rank-level snapshot OFI proxy: a quote moving inward adds new size,
    outward removes old size. Not event OFI or identified aggressive trades."""
    ob, oa = old
    nb, na = new
    out = []
    for (bp0,bq0),(ap0,aq0),(bp,bq),(ap,aq) in zip(ob,oa,nb,na):
        b = (bq if bp >= bp0 else 0) - (bq0 if bp <= bp0 else 0)
        a = (aq if ap <= ap0 else 0) - (aq0 if ap >= ap0 else 0)
        out.append(b-a)
    return out


def counts(row, tenor):
    try:
        b, a = [sum(number(row[f"{tenor}_{side}{i}_count"]) for i in range(1,6))
                for side in ("bid","ask")]
        return b, a
    except (KeyError, ValueError, TypeError):
        return None


def foreign(row, tenor):
    try:
        return tuple(number(row[f"{tenor}_foreign_{side}"]) for side in ("buy","sell"))
    except (KeyError, ValueError, TypeError):
        return None


def completed_seconds(rows):
    """Last actual row per completed wall-clock second; never fill missing seconds.
    Input must be strictly chronological. Last (potentially open) second omitted."""
    pending = None
    previous = None
    bucket = None
    for row in rows:
        t = stamp(row)
        if previous is not None and t <= previous:
            raise ValueError("duplicate/out-of-order timestamp; audit source data")
        previous = t
        second = t.replace(microsecond=0)
        if bucket is not None and second != bucket:
            yield bucket, pending
        bucket, pending = second, row


def features(rows, dv01=None):
    """Each result available only after bucket end; reset on invalid books/gaps.
    Foreign surprise uses previous 60 contiguous valid one-second changes only."""
    if dv01 is not None:
        dv01 = {t:number(dv01[t],0.000001) for t in TENORS}
    prev = None
    hist = {t: deque(maxlen=60) for t in TENORS}
    flow_hist = {t: deque(maxlen=30) for t in TENORS}
    segment = 0
    for second,row in completed_seconds(rows):
        try:
            books = {t:book(row,t) for t in TENORS}
        except (KeyError, ValueError, TypeError):
            prev = None
            for h in (*hist.values(),*flow_hist.values()): h.clear()
            segment += 1
            continue
        if prev is not None and (second-prev[0] != timedelta(seconds=1) or second.date()!=prev[0].date()):
            prev = None
            for h in (*hist.values(),*flow_hist.values()): h.clear()
            segment += 1
        out = {"timestamp":second.isoformat(),"observed_at":stamp(row).isoformat(),"segment":segment}
        for t,(bid,ask) in books.items():
            p = t+"_"
            b,a = [sum(q for _,q in s) for s in (bid,ask)]
            mid = (bid[0][0]+ask[0][0])/2
            spread = ask[0][0]-bid[0][0]
            out.update({p+"bid":bid[0][0],p+"ask":ask[0][0],p+"bid_qty":bid[0][1],
                        p+"ask_qty":ask[0][1],p+"mid":mid,p+"spread":spread,
                        p+"obi1":ratio(bid[0][1],ask[0][1]),p+"obi5":ratio(b,a),
                        p+"wobi":ratio(sum(w*q for w,(_,q) in zip(WEIGHTS,bid)),
                                       sum(w*q for w,(_,q) in zip(WEIGHTS,ask))),
                        p+"micro_offset":spread*ratio(bid[0][1],ask[0][1])/2,
                        p+"bid_concentration":max(q for _,q in bid)/b,
                        p+"ask_concentration":max(q for _,q in ask)/a})
            c=counts(row,t)
            out[p+"count_imbalance"]=ratio(*c) if c else None
            out[p+"bid_avg_order"]=b/c[0] if c and c[0] else None
            out[p+"ask_avg_order"]=a/c[1] if c and c[1] else None
            out[p+"ofi_weighted"]=None
            out.update({p+f"ofi{i}":None for i in range(1,6)})
            out[p+"depth_change"]=None
            out[p+"foreign_delta"]=out[p+"foreign_surprise"]=out[p+"foreign_surprise_z"]=None
            if prev:
                old=prev[2][t]
                vals=ofi(old,(bid,ask))
                # Normalize by average displayed total depth; bounded denominator.
                depth0=sum(q for s in old for _,q in s)
                normal=(depth0+b+a)/2
                for i,v in enumerate(vals,1): out[p+f"ofi{i}"]=v/normal
                out[p+"ofi_weighted"]=sum(w*v for w,v in zip(WEIGHTS,vals))/normal
                out[p+"depth_change"]=(b+a-depth0)/depth0
                flow_hist[t].append(out[p+"ofi_weighted"])
                f0,f1=foreign(prev[1],t),foreign(row,t)
                if f0 and f1 and all(x>=y for x,y in zip(f1,f0)):
                    delta=(f1[0]-f0[0])-(f1[1]-f0[1])
                    out[p+"foreign_delta"]=delta
                    if len(hist[t])==60:
                        out[p+"foreign_surprise"]=delta-mean(hist[t])
                        sd=pstdev(hist[t])
                        if sd>0: out[p+"foreign_surprise_z"]=out[p+"foreign_surprise"]/sd
                    hist[t].append(delta)
                else:
                    hist[t].clear()
            for h in (5,10,30):
                out[p+f"ofi_{h}s"]=sum(list(flow_hist[t])[-h:]) if len(flow_hist[t])>=h else None
        # Signed DV01 flow: positive means duration demand; curve proxy, not positions.
        f3,f10=out["3y_foreign_surprise"],out["10y_foreign_surprise"]
        out["foreign_duration_dv01"]=out["foreign_curve_dv01"]=None
        z3,z10=out["3y_foreign_surprise_z"],out["10y_foreign_surprise_z"]
        out["foreign_curve_z"]=None if z3 is None or z10 is None else (z10-z3)/2
        for t,other in (("3y","10y"),("10y","3y")):
            own,peer=out[t+"_ofi_weighted"],out[other+"_ofi_weighted"]
            out[t+"_joint_ofi"]=None if own is None or peer is None else (own+peer)/2
        if dv01 and f3 is not None and f10 is not None:
            out["foreign_duration_dv01"]=f3*dv01["3y"]+f10*dv01["10y"]
            out["foreign_curve_dv01"]=f10*dv01["10y"]-f3*dv01["3y"]
        prev=(second,row,books)
        yield out


def basis_screen(*, future_bid, future_ask, hedge_buy_equiv, hedge_sell_equiv,
                 extra_cost_points, stress_reserve_points):
    """Executable-equivalent hedge bounds supplied externally, in futures points.
    Must include actual basket bid/ask, carry, repo/borrow and hedge ratio.
    Returns candidate edge only; no claim of a locked-in arbitrage."""
    bid,ask,buy,sell=[number(v,0.000001) for v in (future_bid,future_ask,hedge_buy_equiv,hedge_sell_equiv)]
    if ask <= bid or buy < sell:
        raise ValueError("invalid executable bounds")
    cost=number(extra_cost_points)+number(stress_reserve_points)
    return {"short_future_edge_points":bid-buy-cost,
            "long_future_edge_points":sell-ask-cost}


def research_replay(records, tenor, feature, threshold, horizon, cost_points, tick_value=10000., tick_size=.01):
    """Fixed, predeclared symmetric rule; next full observed second entry, H seconds
    later exit. Uses touch quotes for one contract, non-overlapping positions.
    No execution guarantee; no fills across missing seconds or session changes."""
    if tenor not in TENORS or horizon not in (1,5,10,30,60):
        raise ValueError("invalid tenor/horizon")
    threshold=number(threshold,0.000001)
    cost_points=number(cost_points)
    tick_value=number(tick_value,0.000001)
    tick_size=number(tick_size,0.000001)
    gross=[]; net=[]; skipped=0; i=0
    while i+horizon+1<len(records):
        signal=records[i]
        value=signal.get(feature)
        if value is None or abs(value)<threshold:
            i+=1; continue
        entry,exit=records[i+1],records[i+1+horizon]
        # Signal bucket closes before the entry observation in next bucket.
        if signal["segment"]!=exit["segment"]:
            skipped+=1; i+=1; continue
        buy=value>0
        if min(entry[tenor+("_ask_qty" if buy else "_bid_qty")],
               exit[tenor+("_bid_qty" if buy else "_ask_qty")])<1:
            skipped+=1; i+=1; continue
        pnl=(exit[tenor+"_bid"]-entry[tenor+"_ask"] if buy else
             entry[tenor+"_bid"]-exit[tenor+"_ask"])
        gross.append(pnl); net.append(pnl-cost_points)
        i+=horizon+2
    factor=tick_value/tick_size
    return {"trades":len(net),"skipped":skipped,
            "gross_krw":sum(gross)*factor,"net_krw":sum(net)*factor,
            "win_rate":sum(x>0 for x in net)/len(net) if net else None,
            "mean_net_ticks":mean(net)/tick_size if net else None}


def curve_replay(records, dv01, threshold, horizon, cost_per_contract_points):
    """Long 10Y/short 3Y for positive curve score (reverse for negative).
    Integer nearest-DV01 hedge, one 10Y contract. Not an arbitrage."""
    d3,d10=[number(dv01[t],.000001) for t in TENORS]
    n3=max(1,math.floor(d10/d3+.5))
    threshold=number(threshold,.000001)
    cost=number(cost_per_contract_points)
    if horizon not in (1,5,10,30,60): raise ValueError("invalid horizon")
    net=[]; i=0
    while i+horizon+1<len(records):
        signal=records[i]
        score=signal.get("foreign_curve_z")
        if score is None or abs(score)<threshold:
            i+=1; continue
        entry,exit=records[i+1],records[i+1+horizon]
        if signal["segment"]!=exit["segment"]:
            i+=1; continue
        long10=score>0
        pnl=0.; feasible=True
        for t,long,n in (("10y",long10,1),("3y",not long10,n3)):
            enter,leave=("ask","bid") if long else ("bid","ask")
            if min(entry[t+"_"+enter+"_qty"],exit[t+"_"+leave+"_qty"])<n:
                feasible=False; break
            move=exit[t+"_"+leave]-entry[t+"_"+enter]
            pnl+=n*(move if long else -move)-n*cost
        if feasible:
            net.append(pnl*1_000_000)
            i+=horizon+2
        else: i+=1
    return {"3y_contracts":n3,"10y_contracts":1,
            "residual_dv01_krw_per_bp":d10-n3*d3,"trades":len(net),
            "net_krw":sum(net),"win_rate":sum(x>0 for x in net)/len(net) if net else None}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv",type=Path,help="chronological existing RTD snapshot CSV")
    parser.add_argument("--output",type=Path,required=True,help="new feature CSV (never overwrite)")
    parser.add_argument("--dv01-3y",type=float)
    parser.add_argument("--dv01-10y",type=float)
    parser.add_argument("--evaluate-from",help="predeclared KST date YYYY-MM-DD; evaluation only")
    parser.add_argument("--threshold",type=float,default=.1)
    parser.add_argument("--foreign-z",type=float,default=2.0)
    parser.add_argument("--cost-points",type=float,help="explicit round-trip extra costs beyond touch spread")
    args=parser.parse_args()
    if (args.dv01_3y is None)!=(args.dv01_10y is None): parser.error("provide both DV01s or neither")
    if args.evaluate_from and args.cost_points is None: parser.error("evaluation requires explicit costs")
    dv01=None if args.dv01_3y is None else {"3y":args.dv01_3y,"10y":args.dv01_10y}
    with args.csv.open(encoding="utf-8-sig",newline="") as f:
        records=list(features(csv.DictReader(f),dv01))
    if not records: parser.error("no completed valid seconds")
    with args.output.open("x",encoding="utf-8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(records[0]))
        writer.writeheader(); writer.writerows(records)
    if args.evaluate_from:
        day=datetime.fromisoformat(args.evaluate_from).date()
        test=[r for r in records if datetime.fromisoformat(r["timestamp"]).date()>=day]
        result={}
        for t in TENORS:
            other=TENORS[1-TENORS.index(t)]
            for feature in (t+"_obi1",t+"_obi5",t+"_ofi_weighted",other+"_ofi_weighted",t+"_joint_ofi",t+"_foreign_surprise_z"):
                for h in (1,5,10,30,60):
                    result[f"{t}/{feature}/{h}s"]=research_replay(test,t,feature,args.foreign_z if feature.endswith("_z") else args.threshold,h,args.cost_points)
        if dv01:
            for h in (1,5,10,30,60):
                result[f"curve/foreign_curve_z/{h}s"]=curve_replay(test,dv01,args.foreign_z,h,args.cost_points)
        print(json.dumps(result,indent=2,ensure_ascii=False))
    print(f"Exported {len(records)} completed observed seconds to {args.output}")


if __name__=="__main__":
    main()
