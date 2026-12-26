"""Chronological daily walk-forward grid and paired cost/depth stress.
Every session starts independently; unresolved/open books invalidate rankings.
No aggregate capital allocation or live order placement.
"""
from __future__ import annotations
from dataclasses import replace,asdict
from collections import deque
from itertools import groupby
from pathlib import Path
import argparse,json
from basis_engine import KST,load_master
from curve_lab.cli import config
from curve_lab.feed import bars,csv_rows,json_rows
from curve_lab.engine import Lab,SPECS

def candidates(cfg):
    # Freeze small grid before data inspection; keep exposure sizing unchanged.
    return [replace(cfg,entry_z=z,confirm_bars=n) for z in sorted({cfg.entry_z,max(cfg.exit_z+.25,cfg.entry_z-.25),cfg.entry_z+.5})
            for n in sorted({cfg.confirm_bars,cfg.confirm_bars+1})]

def select(history,name,min_trades):
    """Train-only selection by conservative profit/drawdown; open/unresolved disqualify."""
    if not history:return None
    options=[]
    for i in range(len(history[0])):
        rows=[day[i][name] for day in history]
        if any(s["open_at_end"] or s["unresolved"] for s in rows):continue
        count=sum(s["closed"] for s in rows)
        if count<min_trades:continue
        net=sum(s["net_closed_krw"] for s in rows)
        draw=sum(s["max_closed_drawdown_krw"] for s in rows)
        if net<=0:continue
        options.append((net-draw, net,-i,i))
    return max(options)[-1] if options else None

def daily_summary(lab):
    return {k:s.summary() for k,s in lab.strategies.items()}

def walkforward(source,cfg,train_days=5,min_trades=5,stress_ticks=1.,stress_depth=.5):
    if train_days<1 or min_trades<1 or stress_ticks<0 or not 0<stress_depth<=1:raise ValueError("walk-forward inputs")
    configurations=candidates(cfg);history=deque(maxlen=train_days);results=[]
    for date,group in groupby(source,key=lambda b:b["timestamp"].astimezone(KST).date()):
        chosen={k:select(history,k,min_trades) if len(history)==train_days else None for k in SPECS}
        base_labs=[Lab(c,diagnostics=False) for c in configurations]
        stress_labs={i:Lab(replace(configurations[i],
                                    extra_slippage_ticks_per_future_side=configurations[i].extra_slippage_ticks_per_future_side+stress_ticks,
                                    depth_fraction=min(configurations[i].depth_fraction,stress_depth)),diagnostics=False)
                     for i in set(chosen.values()) if i is not None}
        bars_seen=0
        for bar in group:
            bars_seen+=1
            for lab in base_labs:lab.update(bar)
            for lab in stress_labs.values():lab.update(bar)
        summaries=[daily_summary(l) for l in base_labs]
        stressed={i:daily_summary(l) for i,l in stress_labs.items()}
        row=dict(date=date.isoformat(),bars=bars_seen,train_days_available=len(history),strategies={})
        for k,i in chosen.items():
            row["strategies"][k]=dict(status="not_selected" if i is None else "out_of_sample",
                                        selected_config=i,
                                        base=None if i is None else summaries[i][k],
                                        stress=None if i is None else stressed[i][k])
        results.append(row)
        history.append(summaries)
    aggregate={}
    for k in SPECS:
        a=[r["strategies"][k] for r in results if r["strategies"][k]["status"]=="out_of_sample"]
        def summary(mode):
            vals=[r[mode] for r in a]
            unresolved=sum(v["unresolved"]+v["open_at_end"] for v in vals)
            return dict(selected_days=len(vals),closed=sum(v["closed"] for v in vals),
                        unresolved_or_open=unresolved,net_closed_krw=sum(v["net_closed_krw"] for v in vals),
                        eligible_for_review=bool(vals) and not unresolved and sum(v["closed"] for v in vals)>=min_trades)
        aggregate[k]=dict(base=summary("base"),stress=summary("stress"))
    return dict(method="Rolling past-session selection; next observed KST date OOS; independently restarted books; do not sum strategies",
                train_days=train_days,min_trades=min_trades,stress_ticks=stress_ticks,stress_depth=stress_depth,
                grid=[asdict(c) for c in configurations],daily=results,aggregate=aggregate)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--futures",required=True);p.add_argument("--cash");p.add_argument("--master",default="basis_baskets.json")
    p.add_argument("--archive",default="data/benchmark_versions");p.add_argument("--config",required=True)
    p.add_argument("--train-days",type=int,default=5);p.add_argument("--min-trades",type=int,default=5)
    p.add_argument("--stress-ticks",type=float,default=1.);p.add_argument("--stress-depth",type=float,default=.5)
    p.add_argument("--output",default="curve_walkforward.json")
    a=p.parse_args();cfg=config(a.config)
    source=bars(csv_rows(a.futures),json_rows(a.cash),load_master(a.master),Path(a.archive),cfg.bar_seconds,cfg.cash_lot_krw)
    report=walkforward(source,cfg,a.train_days,a.min_trades,a.stress_ticks,a.stress_depth)
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps(report["aggregate"],ensure_ascii=False,indent=2))
if __name__=="__main__":main()
