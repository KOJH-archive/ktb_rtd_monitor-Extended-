"""Automatic on-the-run mapping from an authorized reference/quote feed.
No guessing vendor RTD symbols or identifying benchmark by issue date alone.
Persist observed versions, and fail closed on missing/mismatched/stale feed.
"""
from __future__ import annotations
import hashlib,json,os,re,tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path
from basis_engine import KST,n,dt,day,age,load_master
TENORS=("2y","3y","5y","10y")
REF_FIELDS=("tenor","bond_code","isin","name","coupon_pct","issue_date","maturity",
            "effective_date","reference_timestamp","source","quote_isin")
QUOTE_FIELDS=("spot_settlement","timestamp","quote_kind","bid","ask","bid_face","ask_face","firm",
              "funding_timestamp","funding_through","repo_pct","haircut_fraction","haircut_funding_pct",
              "short_proceeds_pct","borrow_fee_pct","reinvest_pct","borrow_face")
FIELDS=REF_FIELDS+QUOTE_FIELDS
DEFAULT_STATE=Path(__file__).with_name("data")/"benchmark_status.json"

def date_cell(x):return x.date().isoformat() if isinstance(x,datetime) else day(x).isoformat()
def time_cell(x):
    if isinstance(x,datetime) and x.tzinfo is None:x=x.replace(tzinfo=KST)
    return dt(x).isoformat()

def isin_valid(x):
    if not re.fullmatch(r"KR[A-Z0-9]{9}[0-9]",x):return False
    digits="".join(str(ord(c)-55) if c.isalpha() else c for c in x)
    return sum(sum(int(d) for d in str(int(c)*(2 if i%2 else 1))) for i,c in enumerate(reversed(digits)))%10==0

def parse_table(table, observed, base):
    if not table or tuple(table[0])!=FIELDS:raise ValueError("BenchmarkRTD header mismatch")
    refs={}; quotes={}
    today=observed.astimezone(KST).date()
    for values in table[1:]:
        if not values or not any(v not in (None,"") for v in values):continue
        r=dict(zip(FIELDS,values)); tenor=str(r["tenor"]).strip().lower()
        if tenor not in TENORS or tenor in refs:raise ValueError("duplicate/unknown benchmark tenor")
        code=str(r["bond_code"]).strip(); isin=str(r["isin"]).strip().upper()
        if not re.fullmatch(r"\d{2}-\d{1,3}",code) or not isin_valid(isin):raise ValueError("invalid bond code or ISIN checksum")
        if str(r["quote_isin"]).strip().upper()!=isin:raise ValueError("reference/quote identity mismatch")
        name=str(r["name"]).strip()
        if not re.match(r"^국고\s*\d{5}-\d{4}",name):raise ValueError("not conventional fixed-rate KTB name")
        issue,maturity,effective=map(day,(date_cell(r["issue_date"]),date_cell(r["maturity"]),date_cell(r["effective_date"])))
        if not issue<=effective<=today<maturity:raise ValueError("benchmark not yet active or matured")
        if abs((maturity-issue).days/365.25-int(tenor[:-1]))>0.05:raise ValueError("original tenor mismatch")
        coupon=n(r["coupon_pct"],0,30)
        name_coupon=re.search(r"(\d{5})-(\d{4})",name)
        if abs(int(name_coupon[1])/1000-coupon)>1e-9 or name_coupon[2]!=maturity.strftime("%y%m"):
            raise ValueError("name/coupon/maturity mismatch")
        stamp=time_cell(r["reference_timestamp"]);age(observed,stamp,300)
        source=str(r["source"] or "").strip()
        if not source or len(source)>100:raise ValueError("source identifier required")
        bond=dict(name=name,coupon_pct=coupon,maturity=maturity.isoformat(),isin=isin,issue_date=issue.isoformat())
        old=base["bonds"].get(code)
        if old and any(old[k]!=bond[k] for k in ("isin","coupon_pct","maturity")):raise ValueError("known bond metadata conflict")
        refs[tenor]=dict(code=code,bond=bond,effective_date=effective.isoformat(),source=source)
        quotes[tenor]={k:r.get(k) for k in QUOTE_FIELDS}
    if set(refs)!=set(TENORS):raise ValueError("all four benchmark identities required")
    if len({x["code"] for x in refs.values()})!=4 or len({x["bond"]["isin"] for x in refs.values()})!=4:raise ValueError("duplicate benchmark identity")
    return refs,quotes

def fingerprint(refs):
    raw=json.dumps(refs,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()

def atomic_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=path.name+".",suffix=".tmp")
    try:
        with os.fdopen(fd,"w",encoding="utf-8") as f:json.dump(value,f,ensure_ascii=False,allow_nan=False);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def overlay(base, record, observed):
    out=dict(base);out["bonds"]=dict(base["bonds"])
    out["benchmark_sets"]=[]
    out["benchmark_mode"]="auto_blocked"
    if not record or record.get("status")!="active":return out
    refs=record["refs"]
    if record["version"]!=fingerprint(refs):raise ValueError("benchmark version hash mismatch")
    age(observed,record["observed_at"],6)
    age(observed,record["activated_at"],1e9)
    today=observed.astimezone(KST).date()
    for r in refs.values():out["bonds"][r["code"]]=r["bond"]
    out["benchmark_sets"]=[dict(effective=today.isoformat(),review_before=(today+timedelta(days=1)).isoformat(),
                                 codes={k:v["code"] for k,v in refs.items()},source="authorized reference feed")]
    out["benchmark_mode"]="auto_active";out["benchmark_version"]=record["version"];out["benchmark_activated_at"]=record["activated_at"]
    return out

class RollMonitor:
    def __init__(self,state,base):
        self.state=Path(state);self.base=base;self.pending=None;self.count=0;self.last=None
        if self.state.exists():
            prior=json.loads(self.state.read_text(encoding="utf-8"))
            self.last=prior.get("last_accepted")
            if self.last and fingerprint(self.last["refs"])!=self.last["version"]:raise ValueError("corrupt last benchmark record")
        self.block("startup: waiting for two consecutive matching reference observations",datetime.now(timezone.utc))

    def block(self,reason,observed):
        self.pending=None;self.count=0
        record=dict(status="blocked",reason=str(reason),observed_at=observed.isoformat(),last_accepted=self.last)
        atomic_json(self.state,record)
        return overlay(self.base,record,observed),None,None

    def observe(self,table,observed):
        try:
            refs,quotes=parse_table(table,observed,self.base); version=fingerprint(refs)
            if self.last:
                for tenor,r in refs.items():
                    old=self.last["refs"][tenor]
                    if r["code"]!=old["code"] and (day(r["bond"]["issue_date"])<=day(old["bond"]["issue_date"]) or day(r["effective_date"])<day(old["effective_date"])):
                        raise ValueError("benchmark rollback; investigate source")
                    if r["code"]==old["code"] and any(r["bond"][k]!=old["bond"][k] for k in ("isin","coupon_pct","maturity","issue_date")):
                        raise ValueError("accepted metadata changed")
            if self.pending!=version:self.pending=version;self.count=1
            else:self.count+=1
            if self.count<2:
                record=dict(status="pending",reason="waiting for second matching observation",observed_at=observed.isoformat(),last_accepted=self.last)
                atomic_json(self.state,record)
                return overlay(self.base,record,observed),None,None
            if not self.last or self.last["version"]!=version:
                self.last=dict(refs=refs,version=version,activated_at=observed.isoformat())
                archive=self.state.parent/"benchmark_versions"/(version+".json")
                if not archive.exists():atomic_json(archive,self.last)
            record=dict(status="active",observed_at=observed.isoformat(),last_accepted=self.last,**self.last)
            atomic_json(self.state,record)
            return overlay(self.base,record,observed),quotes,refs
        except (ValueError,KeyError,TypeError,OverflowError) as exc:return self.block(exc,observed)

def live_master(observed, state=DEFAULT_STATE, base=None, *, now=None):
    """Dashboard consumes current status, never backfills new alias into old RTD row."""
    base=load_master() if base is None else base
    state=Path(state); observed=dt(observed); now=now or datetime.now(timezone.utc)
    if not state.exists():
        out=overlay(base,None,now);out["benchmark_reason"]="BenchmarkRTD status not initialized";return out
    try:
        record=json.loads(state.read_text(encoding="utf-8"))
        age(now,record["observed_at"],6)
        if record.get("status")!="active":raise ValueError(record.get("reason","benchmark feed blocked"))
        # The status may be slightly newer than the preceding futures CSV row;
        # activation itself MUST precede the row. Freshness uses current time.
        age(observed,record["activated_at"],1e9)
        out=overlay(base,record,now)
        if observed.astimezone(KST).date()!=now.astimezone(KST).date():raise ValueError("cross-session benchmark")
        return out
    except (OSError,ValueError,KeyError,TypeError,OverflowError) as exc:
        out=overlay(base,None,now);out["benchmark_reason"]=str(exc);return out

def resolve_code(master,value,asof):
    from single_bond_hedge import benchmark_codes
    value=value.strip().lower()
    if value in TENORS:
        try:return benchmark_codes(master,asof)[value]
        except KeyError as exc:raise ValueError("benchmark alias unavailable") from exc
    return value
