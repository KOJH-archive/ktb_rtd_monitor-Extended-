"""KTB cash-settled basket carry and executable-side model; no order routing."""
from __future__ import annotations
import calendar
import json
import math
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from statistics import mean

KST=timezone(timedelta(hours=9))
FACE=100_000_000
MULT=FACE/100
TICK=.01
MASTER=Path(__file__).with_name("basis_baskets.json")


def dt(x):
    t=datetime.fromisoformat(str(x))
    if t.tzinfo is None: raise ValueError("timezone required")
    return t.astimezone(timezone.utc)


def n(x, lo=None, hi=None):
    if isinstance(x,bool): raise ValueError("boolean numeric input")
    x=float(x)
    if not math.isfinite(x) or (lo is not None and x<lo) or (hi is not None and x>hi):
        raise ValueError("number out of range")
    return x


def day(x): return date.fromisoformat(str(x))


def shift_month(d, k):
    y,m=divmod(d.year*12+d.month-1+k,12)
    return date(y,m+1,min(d.day,calendar.monthrange(y,m+1)[1]))


def schedule(bond, settle):
    maturity=day(bond["maturity"])
    if settle>=maturity: raise ValueError("bond matured")
    dates=[]
    k=0
    while True:
        d=shift_month(maturity,-6*k)
        if d<=settle: break
        dates.append(d); k+=1
    return d,list(reversed(dates))


def ai(bond, settle):
    prev,dates=schedule(bond,settle)
    return n(bond["coupon_pct"],0,100)/2*(settle-prev).days/(dates[0]-prev).days


def dirty_from_yield(bond, settle, yield_pct):
    """KRX-style simple first fractional coupon period, semiannual compounding thereafter."""
    prev,dates=schedule(bond,settle)
    q=n(yield_pct,-50,100)/200
    coupon=n(bond["coupon_pct"],0,100)/2
    fraction=(dates[0]-settle).days/(dates[0]-prev).days
    return (sum(coupon/(1+q)**i for i in range(len(dates)))+100/(1+q)**(len(dates)-1))/(1+q*fraction)


def yield_from_dirty(bond, settle, price):
    price=n(price,.0001)
    lo,hi=-50.,100.
    if not dirty_from_yield(bond,settle,hi)<=price<=dirty_from_yield(bond,settle,lo):
        raise ValueError("price outside yield solver range")
    for _ in range(48):
        mid=(lo+hi)/2
        if dirty_from_yield(bond,settle,mid)>price: lo=mid
        else: hi=mid
    return (lo+hi)/2


def standard_price(tenor,yield_pct):
    periods={"3y":6,"10y":20}[tenor]
    q=n(yield_pct,-50,100)/200
    return sum(2.5/(1+q)**i for i in range(1,periods+1))+100/(1+q)**periods


def growth(rate_pct, days):
    return 1+n(rate_pct,-20,100)/100*days/365


def forward_dirty(bond, spot, horizon, dirty, rate, reinvest, borrow_fee=0.):
    """Simple ACT/365 flat term rates; coupon receipts reinvested to horizon.
    Short proceeds rate and lending fee handled separately (fee on initial dirty value).
    Horizon is pricing/fixing date, not futures cash-payment date."""
    if horizon<spot: raise ValueError("spot settlement after fixing")
    _,dates=schedule(bond,spot)
    coupon=n(bond["coupon_pct"],0,100)/2
    fv=n(dirty,.0001)*growth(rate,(horizon-spot).days)
    receipts=sum(coupon*growth(reinvest,(horizon-d).days) for d in dates if d<=horizon)
    return fv-receipts-dirty*n(borrow_fee,0,100)/100*(horizon-spot).days/365


def load_master(path=MASTER):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def age(reference, timestamp, limit):
    a=(reference-dt(timestamp)).total_seconds()
    if not 0<=a<=limit: raise ValueError("future or stale source timestamp")
    return a


def prices(bond, spot, quote):
    kind=quote["quote_kind"]
    if kind=="dirty":
        b,a=n(quote["bid"],.0001),n(quote["ask"],.0001)
    elif kind=="clean":
        b,a=n(quote["bid"],.0001)+ai(bond,spot),n(quote["ask"],.0001)+ai(bond,spot)
    elif kind=="yield_pct":
        # 'bid' means yield on cash buyer's price bid, not numerically lower yield.
        b,a=dirty_from_yield(bond,spot,quote["bid"]),dirty_from_yield(bond,spot,quote["ask"])
    else: raise ValueError("quote_kind must be dirty/clean/yield_pct")
    if b>a: raise ValueError("crossed cash price quote")
    return b,a


def evaluate(snapshot, master=None, quote_max_age=3., funding_max_age=3600., cost_ticks=0., reserve_ticks=0.):
    """Pure calculation. Full source timestamps, sizes, term rates and verified
    contract identity are mandatory. Output is a model, not locked profit."""
    master=load_master() if master is None else master
    now=dt(snapshot["timestamp"])
    contract=snapshot["contract"]
    c=master["contracts"][contract]
    horizon=day(c["fixing_date"]); spot=day(snapshot["spot_settlement"])
    local=now.astimezone(KST).date()
    if not day(c["listed"])<=local<horizon or not local<=spot<horizon:
        raise ValueError("outside listed pre-fixing period or invalid spot settlement")
    qt=n(quote_max_age,.001); ft=n(funding_max_age,.001)
    future=snapshot["future"]
    age(now,future["timestamp"],qt)
    fb,fa=n(future["bid"],.0001),n(future["ask"],.0001)
    if fb>=fa: raise ValueError("crossed/locked future")
    fbs,fas=n(future["bid_qty"],0),n(future["ask_qty"],0)
    if set(snapshot["bonds"])!=set(c["bonds"]): raise ValueError("incomplete or wrong basket")
    detail=[]
    for code in c["bonds"]:
        bond=master["bonds"][code]; q=snapshot["bonds"][code]
        age(now,q["timestamp"],qt); age(now,q["funding_timestamp"],ft)
        if abs((dt(q["timestamp"])-dt(future["timestamp"])).total_seconds())>qt:
            raise ValueError("cash/futures time skew")
        if q["firm"] is not True or future["firm"] is not True:
            raise ValueError("indicative quote")
        if day(q["funding_through"])<day(c["settlement_date"]):
            raise ValueError("term funding does not cover cash settlement")
        b,a=prices(bond,spot,q)
        repo=n(q["repo_pct"],-20,100); haircut=n(q["haircut_fraction"],0,1)
        unsecured=n(q["haircut_funding_pct"],-20,100)
        buy_rate=(1-haircut)*repo+haircut*unsecured
        short_rate=n(q["short_proceeds_pct"],-20,100)
        borrow=n(q["borrow_fee_pct"],0,100)
        reinvest=n(q["reinvest_pct"],-20,100)
        # Short sale proceeds earn short_rate, less borrow fee, and compensate coupons.
        buy_fwd=forward_dirty(bond,spot,horizon,a,buy_rate,reinvest)
        sell_fwd=forward_dirty(bond,spot,horizon,b,short_rate,reinvest,borrow)
        mid=(a+b)/2
        mid_rate=(buy_rate+short_rate-borrow)/2
        mid_fwd=forward_dirty(bond,spot,horizon,mid,mid_rate,reinvest)
        ybuy=yield_from_dirty(bond,horizon,buy_fwd)
        ysell=yield_from_dirty(bond,horizon,sell_fwd)
        ym=yield_from_dirty(bond,horizon,mid_fwd)
        detail.append(dict(code=code,bid=b,ask=a,bid_face=n(q["bid_face"],0),ask_face=n(q["ask_face"],0),
                           borrow_face=n(q["borrow_face"],0),repo_pct=repo,buy_rate=buy_rate,
                           short_rate=short_rate,borrow_fee_pct=borrow,reinvest_pct=reinvest,
                           forward_yield_buy=ybuy,forward_yield_sell=ysell,forward_yield_mid=ym,
                           forward_dirty_buy=buy_fwd,forward_dirty_sell=sell_fwd,mid_fwd=mid_fwd,
                           spot_mid=mid,mid_rate=mid_rate,accrued=ai(bond,spot)))
    tenor=c["tenor"]
    upper=standard_price(tenor,mean(x["forward_yield_buy"] for x in detail))
    lower=standard_price(tenor,mean(x["forward_yield_sell"] for x in detail))
    ym=mean(x["forward_yield_mid"] for x in detail)
    fair=standard_price(tenor,ym)
    if lower>upper: raise ValueError("inverted carry bounds; verify terms")
    # First-order hedge for derivatives of model price wrt individual spot dirty prices.
    k=len(detail); eps=.001
    for x in detail:
        bond=master["bonds"][x["code"]]
        dy=(yield_from_dirty(bond,horizon,x["mid_fwd"]+eps*growth(x["mid_rate"],(horizon-spot).days))-
            yield_from_dirty(bond,horizon,x["mid_fwd"]-eps*growth(x["mid_rate"],(horizon-spot).days)))/(2*eps)
        delta=(standard_price(tenor,ym+.001)-standard_price(tenor,ym-.001))/.002
        x["hedge_face"]=FACE*delta*dy/k
    short_capacity=math.floor(min([fbs]+[x["ask_face"]/x["hedge_face"] for x in detail]))
    long_capacity=math.floor(min([fas]+[min(x["bid_face"],x["borrow_face"])/x["hedge_face"] for x in detail]))
    costs=(n(cost_ticks,0)+n(reserve_ticks,0))*TICK
    return dict(timestamp=now.isoformat(),contract=contract,tenor=tenor,spot_settlement=spot.isoformat(),
                future_bid=fb,future_ask=fa,future_bid_qty=fbs,future_ask_qty=fas,
                fair=fair,upper=upper,lower=lower,basis_mid=(fb+fa)/2-fair,
                short_edge_ticks=(fb-upper-costs)/TICK,long_edge_ticks=(lower-fa-costs)/TICK,
                short_capacity=short_capacity,long_capacity=long_capacity,detail=detail)


def bind_future(cash, row, master):
    """Combine independently time-stamped cash bundle with existing RTD snapshot.
    No automatic rolling symbol inference; future source time and firm status required."""
    contract=cash["contract"]; t=master["contracts"][contract]["tenor"]
    if str(row.get(t+"_contract","")).strip()!=contract:
        raise ValueError("explicit future contract mismatch/missing")
    out=dict(cash)
    out["timestamp"]=row["timestamp_utc"]
    if dt(cash["timestamp"])>dt(out["timestamp"]):
        raise ValueError("future cash bundle")
    out["future"]={"timestamp":row[t+"_book_time"],"bid":row[t+"_best_bid"],
                   "ask":row[t+"_best_ask"],"bid_qty":row[t+"_bid1_qty"],"ask_qty":row[t+"_ask1_qty"],
                   "firm":str(row.get(t+"_book_firm","")).lower() in ("true","1","1.0")}
    return out


def latest_bundles(path, max_bytes=262144, cutoff=None):
    """Bounded tail read for dashboard. Ignore pending partial final JSON line."""
    with Path(path).open("rb") as f:
        f.seek(0,2); end=f.tell(); f.seek(max(0,end-max_bytes))
        raw=f.read()
    lines=raw.splitlines()
    if end>max_bytes: lines=lines[1:]
    if not raw.endswith(b"\n"): lines=lines[:-1]
    result={}
    for line in lines:
        if not line.strip(): continue
        row=json.loads(line)
        if cutoff is not None and dt(row["timestamp"])>dt(cutoff): continue
        if row["contract"] not in result or dt(row["timestamp"])>dt(result[row["contract"]]["timestamp"]):
            result[row["contract"]]=row
    return result
