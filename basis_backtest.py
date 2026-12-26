"""Chronological, fixed-horizon KTB cash/futures paper replay using observed bid/ask."""
from __future__ import annotations
import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from basis_engine import evaluate, load_master, dt, bind_future, n, MULT, KST


def bundles(path):
    with Path(path).open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip(): yield json.loads(line)


def joined(cash_rows, futures_rows, master):
    """Backward/as-of association, never future cash. Both streams chronological."""
    it=iter(cash_rows); pending=next(it,None); latest={}; prev_c=None; prev_f=None
    for row in futures_rows:
        t=dt(row["timestamp_utc"])
        if prev_f is not None and t<=prev_f: raise ValueError("nonmonotonic futures rows")
        prev_f=t
        while pending is not None and dt(pending["timestamp"])<=t:
            u=dt(pending["timestamp"])
            if prev_c is not None and u<prev_c: raise ValueError("nonmonotonic cash rows")
            prev_c=u; latest[pending["contract"]]=pending; pending=next(it,None)
        for tenor in ("3y","10y"):
            contract=str(row.get(tenor+"_contract","")).strip()
            if contract not in latest:
                yield {"timestamp":row["timestamp_utc"],"contract":contract or "unmapped_"+tenor}
                continue
            try: yield bind_future(latest[contract],row,master)
            except (ValueError,KeyError,TypeError):
                # Retain failed observation so replay cannot bridge it.
                yield {"timestamp":row["timestamp_utc"],"contract":contract}


def exit_pnl(entry, exit, direction, cost_ticks):
    """One future and entry delta cash faces. Touch fills; no rehedging.
    Same spot settlement date only; no multi-day P&L or coupon extrapolation."""
    if entry["contract"]!=exit["contract"] or entry["spot_settlement"]!=exit["spot_settlement"]:
        return None
    short=direction=="short_future"
    if min(entry["future_bid_qty"] if short else entry["future_ask_qty"],
           exit["future_ask_qty"] if short else exit["future_bid_qty"])<1: return None
    futures=(entry["future_bid"]-exit["future_ask"] if short else exit["future_bid"]-entry["future_ask"])*MULT
    cash=0.; end={b["code"]:b for b in exit["detail"]}
    for x in entry["detail"]:
        y=end[x["code"]]; face=x["hedge_face"]
        if short:
            if min(x["ask_face"],y["bid_face"])<face:return None
            cash+=(y["bid"]-x["ask"])*face/100
        else:
            if min(x["bid_face"],x["borrow_face"],y["ask_face"])<face:return None
            cash+=(x["bid"]-y["ask"])*face/100
        # Same settlement date: no overnight financing. Fee reserve includes any intraday costs.
    net=futures+cash-n(cost_ticks,0)*10000
    return dict(futures_krw=futures,cash_krw=cash,net_krw=net)


def replay(rows, master, *, horizon, cost_ticks, reserve_ticks, min_edge_ticks,
           quote_max_age=3., funding_max_age=3600., max_gap=3.):
    """Predeclared signal -> next observation -> fixed holding seconds, nonoverlap.
    A lost exit is reported unresolved, not removed from trade counts."""
    h=n(horizon,.001); gap=n(max_gap,.001); threshold=n(min_edge_ticks,0)
    states={}; results=[]; counts=defaultdict(int)
    for raw in rows:
        c=raw["contract"]; t=dt(raw["timestamp"]); state=states.setdefault(c,{})
        old=state.get("time")
        if old is not None and t<=old: raise ValueError("duplicate/out-of-order contract timestamp")
        state["time"]=t
        broken=old is not None and ((t-old).total_seconds()>gap or t.astimezone(KST).date()!=old.astimezone(KST).date())
        try: x=evaluate(raw,master,quote_max_age,funding_max_age,cost_ticks,reserve_ticks)
        except (ValueError,KeyError,TypeError,OverflowError): x=None; counts["invalid"]+=1
        else: counts["valid"]+=1
        if broken or x is None:
            if "entry" in state:
                results.append(dict(contract=c,status="unresolved_gap",entry_time=state["entry"]["timestamp"],direction=state["direction"]))
            # Do not open further simulated positions in contract until unresolved trade reconciled.
            if "entry" in state: state["blocked"]=True
            state.pop("entry",None); state.pop("pending",None)
        if x is None or state.get("blocked"): continue
        if "entry" in state:
            if (t-dt(state["entry"]["timestamp"])).total_seconds()>=h:
                entry=state.pop("entry"); direction=state["direction"]
                pnl=exit_pnl(entry,x,direction,cost_ticks)
                outcome=dict(contract=c,direction=direction,entry_time=entry["timestamp"],exit_time=x["timestamp"],
                             status="closed" if pnl else "unresolved_size_or_settlement")
                if pnl:outcome.update(pnl)
                else:state["blocked"]=True
                results.append(outcome)
            continue
        if "pending" in state:
            direction=state.pop("pending")
            # Recheck candidate and capacity at the actual entry observation.
            if x[direction+"_capacity"]>=1 and x[direction+"_edge_ticks"]>threshold:
                state["entry"]=x;state["direction"]="short_future" if direction=="short" else "long_future"
                counts["entries"]+=1
            continue
        candidates=[d for d in ("short","long") if x[d+"_capacity"]>=1 and x[d+"_edge_ticks"]>threshold]
        if candidates:
            state["pending"]=max(candidates,key=lambda d:x[d+"_edge_ticks"]);counts["signals"]+=1
    for c,state in states.items():
        if "entry" in state:
            results.append(dict(contract=c,status="unresolved_end",entry_time=state["entry"]["timestamp"],direction=state["direction"]))
    summary=dict(counts);closed=[r for r in results if r["status"]=="closed"]
    summary.update(status="no_valid_observations" if not counts["valid"] else ("unresolved_positions" if len(results)>len(closed) else "research_only"),
                   valid=counts["valid"],invalid=counts["invalid"],
                   closed=len(closed),unresolved=len(results)-len(closed),
                   closed_net_krw=sum(r["net_krw"] for r in closed),
                   win_rate=sum(r["net_krw"]>0 for r in closed)/len(closed) if closed else None)
    return results,summary


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cash_jsonl",type=Path)
    p.add_argument("--futures-csv",type=Path,help="optional RTD futures CSV for cash-only bundles")
    p.add_argument("--master",type=Path)
    p.add_argument("--output",type=Path,required=True)
    p.add_argument("--evaluate-from",required=True,help="predeclared KST date YYYY-MM-DD")
    p.add_argument("--horizon",type=float,required=True)
    p.add_argument("--cost-ticks",type=float,required=True)
    p.add_argument("--reserve-ticks",type=float,required=True)
    p.add_argument("--min-edge-ticks",type=float,required=True)
    a=p.parse_args(); master=load_master(a.master) if a.master else load_master()
    start=__import__("datetime").date.fromisoformat(a.evaluate_from)
    rows=bundles(a.cash_jsonl)
    def run(rows):
        rows=(r for r in rows if dt(r["timestamp"]).astimezone(KST).date()>=start)
        return replay(rows,master,horizon=a.horizon,cost_ticks=a.cost_ticks,reserve_ticks=a.reserve_ticks,min_edge_ticks=a.min_edge_ticks)
    if a.futures_csv:
        with a.futures_csv.open(encoding="utf-8-sig",newline="") as f:
            trades,summary=run(joined(rows,csv.DictReader(f),master))
    else: trades,summary=run(rows)
    with a.output.open("x",encoding="utf-8") as f: json.dump({"summary":summary,"trades":trades},f,indent=2)
    print(json.dumps(summary,indent=2))

if __name__=="__main__": main()
