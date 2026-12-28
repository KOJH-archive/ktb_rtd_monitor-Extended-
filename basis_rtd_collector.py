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
from benchmark_roll import FIELDS as BENCH_FIELDS, TENORS, RollMonitor, DEFAULT_STATE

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

def combine_benchmark_rows(table, master, quotes, refs, observed):
    """Build BasisRTD-compatible quote rows; replace static current-benchmark rows
    only with identity-checked feed rows, without inventing RP or source times."""
    if not table or tuple(table[0])!=FIELDS:raise ValueError("BasisRTD header mismatch")
    current={r["code"] for r in refs.values()} if refs else set()
    rows=[list(FIELDS)]+[row for row in table[1:] if len(row)>1 and str(row[1]).strip() not in current]
    if quotes and refs:
        local=observed.astimezone(KST).date()
        for contract,c in master["contracts"].items():
            if not day(c["listed"])<=local<day(c["fixing_date"]):continue
            for tenor,q in quotes.items():
                try:
                    if dt(excel_time(q["timestamp"]))<dt(master["benchmark_activated_at"]):continue
                except (ValueError,TypeError,KeyError):continue
                row=dict(q,contract=contract,bond_code=refs[tenor]["code"])
                rows.append([row.get(k) for k in FIELDS])
    return rows

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook",default="국채선물 호가창.xlsx")
    p.add_argument("--sheet",default="BasisRTD")
    p.add_argument("--output",type=Path,default=Path("data/basis_cash.jsonl"))
    p.add_argument("--hedge-output",type=Path,default=Path("data/basis_hedge_cash.jsonl"))
    p.add_argument("--auto-benchmarks",action="store_true",help="activate identity-checked BenchmarkRTD source")
    p.add_argument("--benchmark-sheet",default="BenchmarkRTD")
    p.add_argument("--init-benchmark-sheet",action="store_true",help="create empty BenchmarkRTD sheet once in the open workbook (no invented formulas)")
    p.add_argument("--benchmark-template",type=Path,help="write one-time benchmark RTD CSV template")
    p.add_argument("--benchmark-state",type=Path,default=DEFAULT_STATE)
    p.add_argument("--template",type=Path,help="write blank CSV template and exit")
    args=p.parse_args();master=load_master()
    if args.benchmark_template:
        with args.benchmark_template.open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=BENCH_FIELDS);w.writeheader()
            for tenor in TENORS:w.writerow({"tenor":tenor})
        return
    if args.template:
        with args.template.open("x",encoding="utf-8-sig",newline="") as f:
            w=csv.DictWriter(f,fieldnames=FIELDS);w.writeheader()
            for c,config in master["contracts"].items():
                for code in dict.fromkeys(config["bonds"]+[v for x in master.get("benchmark_sets",[]) for v in x["codes"].values()]):w.writerow({"contract":c,"bond_code":code})
        return
    from ktb_rtd_monitor import ExcelRtdReader
    if args.init_benchmark_sheet:
        book=ExcelRtdReader(args.workbook,"Sheet1")._connect().book
        if any(sheet.name==args.benchmark_sheet for sheet in book.sheets):
            p.error("benchmark sheet already exists; not overwritten")
        sheet=book.sheets.add(args.benchmark_sheet,after=book.sheets[-1])
        sheet.range("A1").value=[list(BENCH_FIELDS)]+[[tenor]+[None]*(len(BENCH_FIELDS)-1) for tenor in TENORS]
        print("BenchmarkRTD template created. Map verified vendor fields and save the workbook.")
        return
    reader=ExcelRtdReader(args.workbook,args.benchmark_sheet if args.auto_benchmarks else args.sheet)
    monitor=RollMonitor(args.benchmark_state,master) if args.auto_benchmarks else None
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.hedge_output.parent.mkdir(parents=True,exist_ok=True)
    if args.output.resolve()==args.hedge_output.resolve(): p.error("output paths must differ")
    with args.output.open("a",encoding="utf-8",newline="\n") as f, args.hedge_output.open("a",encoding="utf-8",newline="\n") as h:
        try:
            while True:
                start=time.monotonic()
                try:
                    reader._sheet=reader._sheet or reader._connect()
                    if monitor:
                        raw=reader._sheet.range("A1:AB5").options(ndim=2).value
                        try:table=reader._sheet.book.sheets[args.sheet].range("A1:S100").options(ndim=2).value
                        except KeyError:table=[list(FIELDS)]
                        observed=datetime.now(timezone.utc)
                        active,quotes,refs=monitor.observe(raw,observed)
                        # If the reference feed is blocked, do not emit stale
                        # manual benchmark code rows; basket risk remains separate.
                        if not refs:
                            table=[list(FIELDS)]+[r for r in table[1:] if len(r)>1 and str(r[1]).strip() in master["bonds"] and str(r[0]).strip() in master["contracts"] and str(r[1]).strip() in master["contracts"][str(r[0]).strip()]["bonds"]]
                        table=combine_benchmark_rows(table,active,quotes,refs,observed)
                    else:
                        table=reader._sheet.range("A1:S100").options(ndim=2).value
                        observed=datetime.now(timezone.utc);active=master
                    for bundle in normalize_hedges(table,active,observed):
                        if monitor:
                            bundle["benchmark_version"]=active.get("benchmark_version")
                        h.write(json.dumps(bundle,ensure_ascii=False,allow_nan=False)+"\n")
                    h.flush()
                    for bundle in normalize(table,active,observed):
                        f.write(json.dumps(bundle,ensure_ascii=False,allow_nan=False)+"\n")
                    f.flush()
                except Exception as exc:
                    reader._sheet=None
                    if monitor: monitor.block(exc,datetime.now(timezone.utc))
                    print(f"BasisRTD 대기: {exc}")
                time.sleep(max(0,1-(time.monotonic()-start)))
        except KeyboardInterrupt:pass

if __name__=="__main__":main()
