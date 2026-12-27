"""As-of observed RTD records, no forward fill across missing bars or contract roll."""
from __future__ import annotations
import csv,json,math
from pathlib import Path
from dataclasses import dataclass,replace
from datetime import datetime
from basis_engine import dt,day,KST,age,n,prices,yield_from_dirty,dirty_from_yield,standard_price,FACE,MULT
from single_bond_hedge import bpv,standard_yield,benchmark_codes
from benchmark_roll import fingerprint
from curve_lab.execution import ladder

CASH=("2y","3y","5y","10y")
FUT=("f3y","f10y")

@dataclass(frozen=True)
class Quote:
    key:str; code:str; y:float; maturity:float; bpv:float
    bid:float; ask:float; unit:float; bid_size:float; ask_size:float
    borrow_size:float; settlement:str; kind:str; verified:bool=True
    bond:dict|None=None
    bids:tuple=()
    asks:tuple=()
    funding:dict|None=None
    basis:dict|None=None

def master_for_bundle(base,bundle,archive):
    version=bundle.get("benchmark_version")
    if not version:return base
    if not isinstance(version,str) or len(version)!=64 or any(c not in "0123456789abcdef" for c in version):
        raise ValueError("invalid benchmark version")
    doc=json.loads((archive/(version+".json")).read_text(encoding="utf-8"))
    if fingerprint(doc["refs"])!=version or dt(doc["activated_at"])>dt(bundle["timestamp"]):
        raise ValueError("benchmark version unavailable/as-of mismatch")
    local=dt(bundle["timestamp"]).astimezone(KST).date()
    if any(day(x["effective_date"])>local for x in doc["refs"].values()):raise ValueError("benchmark not active")
    from datetime import timedelta
    return {**base,"bonds":{**base["bonds"],**{r["code"]:r["bond"] for r in doc["refs"].values()}},
            "benchmark_sets":[{"effective":local.isoformat(),"review_before":(local+timedelta(days=1)).isoformat(),
                               "codes":{k:v["code"] for k,v in doc["refs"].items()}}]}

def cash_quotes(bundle,now,base,archive,lot):
    m=master_for_bundle(base,bundle,archive);spot=day(bundle["spot_settlement"])
    local=now.astimezone(KST).date()
    if dt(bundle["timestamp"])>now or not local<=spot or (spot-local).days>7:raise ValueError("cash settlement or timestamp")
    bm=benchmark_codes(m,local);out={}
    for k in CASH:
        try:
            code=bm[k];b=m["bonds"][code];q=bundle["bonds"][code]
            age(now,q["timestamp"],3)
            if q["firm"] is not True:continue
            bid,ask=prices(b,spot,q);y=yield_from_dirty(b,spot,(bid+ask)/2)
            out[k]=Quote(k,code,y,(day(b["maturity"])-spot).days/365.25,
                         bpv(lambda r:dirty_from_yield(b,spot,r),y,face=lot),
                         bid,ask,lot/100,n(q.get("bid_face",0),0)/lot,n(q.get("ask_face",0),0)/lot,
                         n(q.get("borrow_face",0),0)/lot,spot.isoformat(),"cash",True,b,funding=q)
        except (ValueError,KeyError,TypeError,OverflowError):continue
    return out

def futures_quotes(row,now,master,allow_unverified=False):
    out={};local=now.astimezone(KST).date()
    for tenor in ("3y","10y"):
        try:
            code=str(row.get(tenor+"_contract","")).strip(); spec=master["contracts"][code]
            if spec["tenor"]!=tenor or not day(spec["listed"])<=local<day(spec["fixing_date"]):continue
            firm=row.get(tenor+"_book_firm");stamp=row.get(tenor+"_book_time");verified=True
            if firm not in ("",None) and str(firm).lower() not in ("true","1","1.0"):continue
            if firm in ("",None) or stamp in ("",None):verified=False
            if stamp not in ("",None):age(now,stamp,3)
            if not verified and not allow_unverified:continue
            bid=n(row[tenor+"_best_bid"],.0001);ask=n(row[tenor+"_best_ask"],.0001)
            if bid>=ask:continue
            y=standard_yield(tenor,(bid+ask)/2);key="f"+tenor
            out[key]=Quote(key,code,y,float(tenor[:-1]),bpv(lambda r:standard_price(tenor,r),y),
                           bid,ask,MULT,n(row.get(tenor+"_bid1_qty",0),0),n(row.get(tenor+"_ask1_qty",0),0),
                           math.inf,local.isoformat(),"future",verified,
                           bids=ladder(row,tenor,"bid",bid,n(row.get(tenor+"_bid1_qty",0),0)),
                           asks=ladder(row,tenor,"ask",ask,n(row.get(tenor+"_ask1_qty",0),0)))
        except (ValueError,KeyError,TypeError,OverflowError):continue
    return out

def json_rows(path):
    if path is None:return
    with Path(path).open(encoding="utf-8-sig") as f:
        for line in f:
            if line.strip():yield json.loads(line)

def csv_rows(path):
    with Path(path).open(encoding="utf-8-sig",newline="") as f:yield from csv.DictReader(f)

def assemble(old,s,latest,base,archive,lot,allow_unverified):
    quote=futures_quotes(old,s,base,allow_unverified)
    contracts=[str(old.get(k+"_contract","")).strip() for k in ("3y","10y")]
    options=[latest[x] for x in contracts if x in latest]
    # Basket diagnostics use each future’s own bundle, not the benchmark proxy.
    from curve_lab.carry import basket_metrics
    for key in FUT:
        if key in quote and quote[key].code in latest:
            metrics=basket_metrics(latest[quote[key].code],old,base,archive,s)
            quote[key]=replace(quote[key],basis=metrics)
    partial={}
    for bundle in sorted(options,key=lambda x:dt(x["timestamp"]),reverse=True):
        try:
            c=cash_quotes(bundle,s,base,archive,lot)
            if len(c)==4:quote.update(c);return quote
            if len(c)>len(partial):partial=c
        except (ValueError,KeyError,TypeError,OSError,OverflowError):continue
    quote.update(partial)
    return quote

def master_observation(row):
    """Master-only values intentionally separate from verified instrument Quote."""
    if row.get("source")!="checkexpert_excel_master":return None
    fields=["cash_3y_yield_pct","cash_5y_yield_pct","cash_10y_yield_pct","cash_3s5s_bp",
            "cash_5s10s_bp","cash_spread_bp","cash_3s5s10s_belly_bp","futures_yield_spread_bp",
            "f3_contracts_per_f10_bpv_proxy","read_span_ms"]
    for k in FUT:
        t=k[1:]+"_"
        fields.extend(t+x for x in ("trade_price","weighted_obi","count_imbalance","foreign_net","standard_bpv_krw","cash_minus_futures_yield_bp"))
    out={"status":"observation_only","source_time_verified":False}
    for k in fields:
        try:out[k]=n(row[k])
        except (ValueError,KeyError,TypeError):out[k]=None
    return out

def bars(futures,cash,base,archive,seconds,lot,allow_unverified=False,max_close_age=3):
    """Last real row of completed wall-clock bar, known only at following observation.
    Cash asof the selected futures row; version history required on new mappings.
    Gaps are explicit in bucket index; incomplete final bucket excluded."""
    it=iter(cash);p=next(it,None); latest={};prev_c=None;prev_f=None;old=None;bucket=None
    for row in futures:
        t=dt(row["timestamp_utc"])
        if prev_f is not None and t<=prev_f:raise ValueError("nonmonotonic futures data")
        prev_f=t;idx=int(t.timestamp())//seconds
        if bucket is not None and idx!=bucket:
            s=dt(old["timestamp_utc"])
            # don't use a stale last tick at a distant bar boundary
            quote={}
            if 0<=(bucket+1)*seconds-s.timestamp()<=max_close_age and idx==bucket+1:
                while p is not None and dt(p["timestamp"])<=s:
                    u=dt(p["timestamp"])
                    if prev_c and u<prev_c:raise ValueError("nonmonotonic cash data")
                    prev_c=u;latest[p["contract"]]=p;p=next(it,None)
                quote=assemble(old,s,latest,base,archive,lot,allow_unverified)
            yield dict(bucket=bucket,timestamp=s,available_at=t,quotes=quote,master_observation=master_observation(old) if idx==bucket+1 and 0<=(bucket+1)*seconds-s.timestamp()<=max_close_age else None)
        old=row;bucket=idx
