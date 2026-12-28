"""Indicative key-rate exposure and nonnegative integer 3Y/10Y hedge research.
YTM cash-flow risk distribution, not a bootstrapped zero curve or calibrated beta.
No execution authorization. All vectors are KRW/bp for long positions.
"""
from __future__ import annotations
import math
from statistics import mean
from basis_engine import FACE,KST,dt,day,n,age,schedule,prices,forward_dirty,yield_from_dirty
from single_bond_hedge import evaluate_single_bonds,benchmark_codes,standard_yield,bpv
from basis_engine import standard_price

KEYS=(.5,1.,2.,3.,5.,10.,20.,30.)
def years(a,b): return (b-a).days/365.25

def weights(t):
    if t<=KEYS[0]: return [1.]+[0.]*(len(KEYS)-1)
    if t>=KEYS[-1]: return [0.]*(len(KEYS)-1)+[1.]
    w=[0.]*len(KEYS)
    for i in range(len(KEYS)-1):
        if KEYS[i]<=t<=KEYS[i+1]:
            u=(t-KEYS[i])/(KEYS[i+1]-KEYS[i]);w[i]=1-u;w[i+1]=u;break
    return w

def cashflow_distribution(cashflows,y,offset=0):
    """Positive cash-flow dollar-duration weights, allocated by linear key-rate hats."""
    q=1+n(y,-49,99)/200
    v=[0.]*len(KEYS)
    for t,amount in cashflows:
        if t<=0: continue
        d=amount*t/q**(2*t+1)
        for i,w in enumerate(weights(t+offset)):v[i]+=w*d
    total=sum(v)
    if total<=0:raise ValueError("empty risk cashflows")
    return [x/total for x in v]

def bond_distribution(bond,settle,y,anchor=None):
    _,dates=schedule(bond,settle); anchor=anchor or settle
    return cashflow_distribution([(years(settle,d),n(bond["coupon_pct"],0,100)/2+(100 if d==dates[-1] else 0)) for d in dates],y,years(anchor,settle))

def standard_distribution(tenor,y,offset):
    k={"3y":6,"10y":20}[tenor]
    return cashflow_distribution([(i/2,2.5+(100 if i==k else 0)) for i in range(1,k+1)],y,offset)

def interpolate(points,t):
    points=sorted(points)
    if len(points)<2 or t<points[0][0] or t>points[-1][0]:return None
    for (a,x),(b,y) in zip(points,points[1:]):
        if a<=t<=b and b>a:return x+(t-a)/(b-a)*(y-x)
    return None

def risk_measure(v):
    return dict(parallel_bpv=sum(v),gross_key_bpv=sum(abs(x) for x in v),
                stress_parallel10=-10*sum(v),
                stress_steepener5=-sum(x*max(-5,min(5,(k-3)*5/7)) for k,x in zip(KEYS,v)),
                stress_butterfly5=-sum(x*(5 if k in (3.,5.) else -5) for k,x in zip(KEYS,v)),
                worst_independent_5bp=-5*sum(abs(x) for x in v))

def residual(c,hedges,qty):
    return [x-sum(h[i]*q for h,q in zip(hedges,qty)) for i,x in enumerate(c)]

def score(v):
    # penalize both node mismatch and parallel residual equally in squared units
    return sum(x*x for x in v)+sum(v)**2

def dot(a,b):return sum(x*y for x,y in zip(a,b))+sum(a)*sum(b)

def optimize(c,hedges,max_contracts=2000):
    """Exact bounded nonnegative integer search for two short futures legs.
    For each first-leg quantity, minimize convex quadratic over second leg.
    No transaction costs or liquidity in objective; research only.
    """
    cap=int(n(max_contracts,0,10000))
    if len(hedges)!=2:raise ValueError("two hedge legs required")
    a,b=hedges
    best=None
    for i in range(cap+1):
        r=residual(c,[a],[i]); opt=max(0,min(cap,dot(r,b)/dot(b,b)))
        for j in {math.floor(opt),math.ceil(opt)}:
            v=residual(c,hedges,[i,j]); key=(score(v),i+j,i,j)
            if best is None or key<best[0]:best=(key,[i,j],v)
    return dict(quantities=best[1],residual=best[2],**risk_measure(best[2]))

def forward_mid(bond,spot,fix,q,now,settlement):
    age(now,q["funding_timestamp"],3600)
    if day(q["funding_through"])<settlement:raise ValueError("term funding missing")
    b,a=prices(bond,spot,q);h=n(q["haircut_fraction"],0,1)
    rr=(1-h)*n(q["repo_pct"],-20,100)+h*n(q["haircut_funding_pct"],-20,100)
    fwd=forward_dirty(bond,spot,fix,(a+b)/2,rr,n(q["reinvest_pct"],-20,100))
    return yield_from_dirty(bond,fix,fwd)

def analyze(snapshot,master,result=None):
    result=result or evaluate_single_bonds(snapshot,master)
    now=dt(snapshot["timestamp"]);spot=day(snapshot["spot_settlement"]);c=master["contracts"][snapshot["contract"]]
    fix=day(c["fixing_date"]); settlement=day(c["settlement_date"])
    by={r["code"]:r for r in result["rows"] if r["status"]=="ok"}
    bm=benchmark_codes(master,now.astimezone(KST).date())
    points=[]; fwdpoints=[]
    for code in bm.values():
        if code not in by:continue
        bond=master["bonds"][code]
        points.append((years(spot,day(bond["maturity"])),by[code]["yield_pct"]))
        try:fwdpoints.append((years(fix,day(bond["maturity"])),forward_mid(bond,spot,fix,snapshot["bonds"][code],now,settlement)))
        except (ValueError,KeyError,TypeError):pass
    def basket_curve(points,settle):
        vals=[interpolate(points,years(settle,day(master["bonds"][b]["maturity"]))) for b in c["bonds"]]
        return mean(vals) if all(v is not None for v in vals) else None
    basket_spot=basket_curve(points,spot)
    basket_forward=basket_curve(fwdpoints,fix)
    # Full-basket risk proxy: equal fixing-yield sensitivities, normalized to futures BPV.
    try:
        distributions=[bond_distribution(master["bonds"][code],fix,
                        forward_mid(master["bonds"][code],spot,fix,snapshot["bonds"][code],now,settlement),spot) for code in c["bonds"] if code in by]
        if len(distributions)!=len(c["bonds"]):raise ValueError("missing basket")
        fw=[mean(x[i] for x in distributions) for i in range(len(KEYS))]
        method="basket_forward_proxy"
    except (ValueError,KeyError,TypeError):
        fw=standard_distribution(c["tenor"],result["future_yield_pct"],years(spot,fix));method="standard_proxy"
    fvec=[w*result["future_bpv_per_contract"] for w in fw]
    rows={}
    for code,b in by.items():
        bond=master["bonds"][code]; t=years(spot,day(bond["maturity"]))
        cashvec=[w*b["cash_bpv_total"] for w in bond_distribution(bond,spot,b["yield_pct"])]
        res=residual(cashvec,[fvec],[b["contracts_integer"]])
        x,z=interpolate(points,t),basket_spot
        curve_gap=None if x is None or z is None else (x-z)*100
        raw=(b["yield_pct"]-result["future_yield_pct"])*100
        fgap=fcorr=None
        try:
            fy=forward_mid(bond,spot,fix,snapshot["bonds"][code],now,settlement)
            fgap=(fy-result["future_yield_pct"])*100
            x,z=interpolate(fwdpoints,years(fix,day(bond["maturity"]))),basket_forward
            if x is not None and z is not None: fcorr=fgap-(x-z)*100
        except (ValueError,KeyError,TypeError):pass
        rows[code]=dict(cash_vector=cashvec,residual=res,raw_gap_bp=raw,curve_gap_bp=curve_gap,
                        curve_adjusted_spot_gap_bp=None if curve_gap is None else raw-curve_gap,
                        forward_gap_bp=fgap,curve_adjusted_forward_gap_bp=fcorr,**risk_measure(res))
    return dict(contract=snapshot["contract"],keys=KEYS,future_vector=fvec,future_method=method,rows=rows,
                benchmark_count=len(points),forward_benchmark_count=len(fwdpoints))
