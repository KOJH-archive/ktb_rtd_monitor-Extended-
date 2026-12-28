"""Hold-to-settlement scenario using entry executable quote and actual final settlement.
Not an execution ledger: assumes entry/exit touch delivery, locked stated financing."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from basis_engine import evaluate, load_master, forward_dirty, prices, dt, day, age, n, MULT


def settlement_result(entry_raw, final, direction, master, *, cost_ticks, margin_cost_krw):
    entry=evaluate(entry_raw,master,cost_ticks=cost_ticks,reserve_ticks=0)
    c=master["contracts"][entry["contract"]]
    if final["contract"]!=entry["contract"]: raise ValueError("contract mismatch")
    if direction not in ("short_future","long_future"): raise ValueError("invalid direction")
    now=dt(final["timestamp"])
    if now<=dt(entry["timestamp"]): raise ValueError("nonchronological settlement")
    unwind=day(final["cash_settlement_date"])
    if unwind!=day(c["settlement_date"]):raise ValueError("cash unwind must settle on contract cash-settlement date")
    from basis_engine import KST
    if now.astimezone(KST).date()<day(c["fixing_date"]):raise ValueError("settlement before fixing")
    fixing_time=dt(final["final_price_timestamp"])
    if fixing_time>now or fixing_time.astimezone(KST).date()<day(c["fixing_date"]):
        raise ValueError("invalid official settlement observation time")
    settlement=n(final["official_final_price"],.0001)
    if final["official_source"].strip()=="" or final["official_verified"] is not True:
        raise ValueError("official final price source/verification required")
    short=direction=="short_future"
    if entry["short_capacity" if short else "long_capacity"]<1:
        raise ValueError("insufficient entry size")
    futures=(entry["future_bid"]-settlement if short else settlement-entry["future_ask"])*MULT
    spot=day(entry["spot_settlement"]);cash=0.
    if set(final["bonds"])!=set(c["bonds"]):raise ValueError("incomplete exit basket")
    details=[]
    for x in entry["detail"]:
        code=x["code"];b=master["bonds"][code];q=final["bonds"][code]
        age(now,q["timestamp"],3.)
        if q["firm"] is not True:raise ValueError("indicative exit quote")
        bid,ask=prices(b,unwind,q);face=x["hedge_face"]
        if n(q["bid_face" if short else "ask_face"],0)<face:raise ValueError("insufficient exit size")
        # Carry on entry dirty and coupons until actual cash-settlement date.
        if short:
            carried=forward_dirty(b,spot,unwind,x["ask"],x["buy_rate"],x["reinvest_pct"])
            leg=(bid-carried)*face/100
        else:
            carried=forward_dirty(b,spot,unwind,x["bid"],x["short_rate"],x["reinvest_pct"],x["borrow_fee_pct"])
            leg=(carried-ask)*face/100
        cash+=leg
        details.append({"code":code,"hedge_face":face,"cash_pnl_krw":leg})
    extra=n(cost_ticks,0)*10000+n(margin_cost_krw,0)
    return {"status":"hold_to_settlement_scenario","contract":entry["contract"],"direction":direction,
            "entry_time":entry["timestamp"],"exit_time":now.isoformat(),"futures_krw":futures,
            "cash_including_model_carry_krw":cash,"extra_cost_krw":extra,
            "net_krw":futures+cash-extra,"detail":details}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--entry",type=Path,required=True,help="one complete entry JSON object")
    p.add_argument("--final",type=Path,required=True,help="official settlement + cash unwind JSON object")
    p.add_argument("--direction",choices=("short_future","long_future"),required=True)
    p.add_argument("--cost-ticks",type=float,required=True)
    p.add_argument("--margin-cost-krw",type=float,required=True)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=settlement_result(json.loads(a.entry.read_text(encoding="utf-8")),
                             json.loads(a.final.read_text(encoding="utf-8")),a.direction,load_master(),
                             cost_ticks=a.cost_ticks,margin_cost_krw=a.margin_cost_krw)
    with a.output.open("x",encoding="utf-8") as f:json.dump(result,f,indent=2,ensure_ascii=False)
    print(json.dumps(result,indent=2,ensure_ascii=False))

if __name__=="__main__": main()
