"""Read a user-mapped Excel BasisRTD sheet; append observed cash bundles only."""
from __future__ import annotations
import argparse
import csv
import json
import time
from datetime import datetime, date, timezone
from pathlib import Path
from basis_engine import KST, dt, day, n, load_master
from single_bond_hedge import eligible_codes, benchmark_codes

FIELDS=("contract","bond_code","spot_settlement","timestamp","quote_kind","bid","ask",
        "bid_face","ask_face","firm","funding_timestamp","funding_through","repo_pct",
        "haircut_fraction","haircut_funding_pct","short_proceeds_pct","borrow_fee_pct",
        "reinvest_pct","borrow_face")


def excel_time(value):
    if isinstance(value,datetime):
        return (value.replace(tzinfo=KST) if value.tzinfo is None else value).isoformat()
    return dt(value).isoformat()


def excel_date(value):
    return value.date().isoformat() if isinstance(value,datetime) else day(value).isoformat()


def firm(value):
    return value is True or str(value).strip().lower() in ("true","1","1.0")


def normalize(table, master, observed):
    """Header+rows -> complete contract bundles. Invalid/missing contract skipped;
    raw quotes retain source times and never acquire fabricated timestamps."""
    if not table or tuple(table[0])!=FIELDS: raise ValueError("BasisRTD header mismatch")
    groups={};bad=set()
    for values in table[1:]:
        if not values or not any(v not in (None,"") for v in values): continue
        row=dict(zip(FIELDS,values));c=str(row.get("contract","")).strip()
        if c not in master["contracts"]:continue
        try:
            code=str(row["bond_code"]).strip()
            if code not in master["contracts"][c]["bonds"]:
                if code in benchmark_codes(master,observed.astimezone(KST).date()).values(): continue
                raise ValueError("wrong bond")
            q={k:row[k] for k in FIELDS[3:]}
            q["timestamp"]=excel_time(q["timestamp"])
            q["funding_timestamp"]=excel_time(q["funding_timestamp"])
            q["funding_through"]=excel_date(q["funding_through"])
            q["firm"]=firm(q["firm"])
            if q["quote_kind"] not in ("dirty","clean","yield_pct"):raise ValueError("bad quote kind")
            for k in ("bid","ask","bid_face","ask_face","repo_pct","haircut_fraction","haircut_funding_pct",
                      "short_proceeds_pct","borrow_fee_pct","reinvest_pct","borrow_face"):
                q[k]=n(q[k])
            if dt(q["timestamp"])>observed or dt(q["funding_timestamp"])>observed:raise ValueError("future source")
            spot=excel_date(row["spot_settlement"])
            group=groups.setdefault(c,{"contract":c,"timestamp":observed.isoformat(),"spot_settlement":spot,"bonds":{}})
            if group["spot_settlement"]!=spot or code in group["bonds"]:raise ValueError("duplicate/inconsistent basket")
            group["bonds"][code]=q
        except (ValueError,TypeError,KeyError,OverflowError):bad.add(c)
    return [g for c,g in groups.items() if c not in bad and set(g["bonds"])==set(master["contracts"][c]["bonds"])]



def normalize_hedges(table, master, observed):
    """Risk-only stream: retain each valid individual firm quote even without RP.
    Full basket/funding normalization remains separate and unchanged.
    """
    if not table or tuple(table[0])!=FIELDS: raise ValueError("BasisRTD header mismatch")
    groups={}; bad=set()
    for values in table[1:]:
        if not values or not any(v not in (None,"") for v in values): continue
        row=dict(zip(FIELDS,values)); c=str(row.get("contract","")).strip()
        if c not in master["contracts"]: continue
        try:
            code=str(row["bond_code"]).strip()
            if code not in eligible_codes(master,c,observed.astimezone(KST).date()): continue
            spot=excel_date(row["spot_settlement"])
            stamp=excel_time(row["timestamp"])
            if dt(stamp)>observed: continue
            kind=row["quote_kind"]
            if kind not in ("dirty","clean","yield_pct") or not firm(row["firm"]): continue
            q=dict(timestamp=stamp,quote_kind=kind,bid=n(row["bid"]),ask=n(row["ask"]),firm=True)
            # Optional size and funding fields are independent of risk calculation.
            for key in ("bid_face","ask_face","borrow_face","repo_pct","haircut_fraction","haircut_funding_pct",
                        "short_proceeds_pct","borrow_fee_pct","reinvest_pct"):
                try: q[key]=n(row.get(key))
                except (ValueError,TypeError): pass
            try:
                q["funding_timestamp"]=excel_time(row.get("funding_timestamp"))
                q["funding_through"]=excel_date(row.get("funding_through"))
            except (ValueError,TypeError): pass
            group=groups.setdefault(c,dict(contract=c,timestamp=observed.isoformat(),spot_settlement=spot,bonds={}))
            if group["spot_settlement"]!=spot or code in group["bonds"]:
                bad.add(c); continue
            group["bonds"][code]=q
        except (ValueError,TypeError,KeyError,OverflowError): continue
    return [g for c,g in groups.items() if c not in bad]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook",default="국채선물 호가창.xlsx")
    p.add_argument("--sheet",default="BasisRTD")
    p.add_argument("--output",type=Path,default=Path("data/basis_cash.jsonl"))
    p.add_argument("--hedge-output",type=Path,default=Path("data/basis_hedge_cash.jsonl"))
    p.add_argument("--template",type=Path,help="write blank CSV template and exit")
    args=p.parse_args();master=load_master()
    if args.template:
        with args.template.open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
            for c,config in master["contracts"].items():
                for code in dict.fromkeys(config["bonds"]+[v for x in master.get("benchmark_sets",[]) for v in x["codes"].values()]):w.writerow({"contract":c,"bond_code":code})
        return
    from ktb_rtd_monitor import ExcelRtdReader
    reader=ExcelRtdReader(args.workbook,args.sheet)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.hedge_output.parent.mkdir(parents=True,exist_ok=True)
    if args.output.resolve()==args.hedge_output.resolve(): p.error("output paths must differ")
    with args.output.open("a",encoding="utf-8",newline="\n") as f, args.hedge_output.open("a",encoding="utf-8",newline="\n") as h:
        try:
            while True:
                start=time.monotonic()
                try:
                    reader._sheet=reader._sheet or reader._connect()
                    table=reader._sheet.range("A1:S100").options(ndim=2).value
                    observed=datetime.now(timezone.utc)
                    for bundle in normalize_hedges(table,master,observed):
                        h.write(json.dumps(bundle,ensure_ascii=False,allow_nan=False)+"\n")
                    h.flush()
                    for bundle in normalize(table,master,observed):
                        f.write(json.dumps(bundle,ensure_ascii=False,allow_nan=False)+"\n")
                    f.flush()
                except Exception as exc:
                    reader._sheet=None
                    print(f"BasisRTD 대기: {exc}")
                time.sleep(max(0,1-(time.monotonic()-start)))
        except KeyboardInterrupt:pass

if __name__=="__main__":main()
