"""Cash-flow key rate repricing; funding-model basket-delta mapped future risk."""
from __future__ import annotations
from datetime import date
import numpy as np
from curve_lab.models import cashflows

def cash_krd(flows,price,face,pillars,discounts):
    """Fit constant z spread to observed dirty price; central +/-1bp zero-node bumps.
    Log-discount interpolation at original curve, linear key-rate hat bumps.
    Flat bump extrapolation outside pillar grid. No rates inferred beyond observed grid."""
    t=np.array([x[0] for x in flows]);amount=np.array([x[1] for x in flows])
    p=np.asarray(pillars);ld=np.asarray(np.log(discounts))
    if np.any(t<=0) or price<=0 or face<=0:raise ValueError("invalid cashflow")
    # Flat zero extrapolation above last, first segment flat forward.
    log=np.interp(t,np.r_[0.,p],np.r_[0.,ld])
    log=np.where(t>p[-1],ld[-1]*t/p[-1],log)
    lo,hi=-1.,1.
    def pv(z):return float(amount@np.exp(log-z*t))
    if not pv(hi)<=price<=pv(lo):raise ValueError("price cannot calibrate z spread")
    for _ in range(45):
        mid=(lo+hi)/2
        if pv(mid)>price:lo=mid
        else:hi=mid
    pv0=amount*np.exp(log-(lo+hi)/2*t)
    hats=np.array([np.interp(t,p,w) for w in np.eye(len(p))])
    v=(np.sinh(.0001*hats*t)@pv0)*face/100
    return v

def vectors(quotes,curve):
    if curve is None:return {}
    p=curve["maturities"];d=curve["discount_factors"];out={}
    for key,q in quotes.items():
        try:
            if q.kind=="cash":
                v=cash_krd(cashflows(q.bond,date.fromisoformat(q.settlement)),(q.bid+q.ask)/2,q.unit*100,p,d)
                method="cash_zero_curve_repricing"
            elif q.basis and q.basis["status"]=="available":
                v=sum((cash_krd(cashflows(r["bond"],date.fromisoformat(r["settlement"])),r["dirty"],r["hedge_face"],p,d)
                       for r in q.basis["basket_components"]),start=np.zeros(len(p)))
                method="actual_basket_model_delta_zero_curve"
            else:
                # Standard coupon instrument proxy, not settlement-basket sensitivity.
                n=int(q.maturity*2)
                v=cash_krd([(i/2,2.5+(100 if i==n else 0)) for i in range(1,n+1)],
                           (q.bid+q.ask)/2,q.unit*100,p,d)
                method="standard_coupon_proxy"
            out[key]=dict(vector=v.tolist(),method=method)
        except (ValueError,TypeError,KeyError,OverflowError,FloatingPointError):continue
    return out

def portfolio(keys,qty,vectors,pillars):
    if any(k not in vectors for k,n in zip(keys,qty) if n!=0):return None
    v=sum((n*np.asarray(vectors[k]["vector"]) for k,n in zip(keys,qty) if n!=0),start=np.zeros(len(pillars)))
    return dict(pillars_years=pillars,signed_krd_krw_per_bp=v.tolist(),net_krd_krw_per_bp=float(v.sum()),
                gross_krd_krw_per_bp=float(np.abs(v).sum()),independent_node_5bp_krw=float(5*np.abs(v).sum()),
                methods={k:vectors[k]["method"] for k,n in zip(keys,qty) if n!=0})
