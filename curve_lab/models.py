"""Small curve math; units: yields percent, yield changes bp, BPV KRW/bp."""
from __future__ import annotations
import math
import numpy as np
from basis_engine import schedule

def cashflows(bond,settle):
    _,ds=schedule(bond,settle)
    return [( (d-settle).days/365.25, float(bond["coupon_pct"])/2+(100 if d==ds[-1] else 0)) for d in ds]

def bootstrap(bonds):
    """Fit dirty prices exactly using piecewise log-linear discount factors.
    Four coupon bonds do not identify short-end independently; first segment flat forward.
    bonds: iterable (bond metadata, settlement date, dirty mid), same settlement."""
    data=sorted(bonds,key=lambda x:x[0]["maturity"])
    if len(data)<3 or len({b[1] for b in data})!=1:raise ValueError("same settlement and >=3 bonds required")
    ts=[0.];logs=[0.]
    for bond,settle,price in data:
        flows=cashflows(bond,settle); T=flows[-1][0]
        if T<=ts[-1] or not math.isfinite(price) or price<=0:raise ValueError("invalid curve pillar")
        def pv(logd):
            return sum(a*math.exp(float(np.interp(t,ts+[T],logs+[logd]))) for t,a in flows)
        lo,hi=-20.,5.
        if not pv(lo)<=price<=pv(hi):raise ValueError("curve cannot fit dirty price")
        for _ in range(60):
            mid=(lo+hi)/2
            if pv(mid)<price:lo=mid
            else:hi=mid
        ts.append(T);logs.append((lo+hi)/2)
    zero=[-100*d/t for t,d in zip(ts[1:],logs[1:])]
    forward=[-100*(b-a)/(v-u) for a,b,u,v in zip(logs,logs[1:],ts,ts[1:])]
    return dict(maturities=ts[1:],discount_factors=[math.exp(x) for x in logs[1:]],zero_pct=zero,segment_forward_pct=forward)

def nelson_siegel(maturities,yields,decay=.6):
    """Fixed decay in 1/year. Cross-section descriptive fit, not arbitrage-free forecast."""
    t=np.asarray(maturities,float);y=np.asarray(yields,float)
    if len(t)<4 or np.any(t<=0) or decay<=0:raise ValueError("four positive maturity points required")
    l=-np.expm1(-decay*t)/(decay*t); X=np.column_stack([np.ones(len(t)),l,l-np.exp(-decay*t)])
    beta,_,rank,_=np.linalg.lstsq(X,y,rcond=None)
    if rank!=3 or np.linalg.cond(X)>1e4:raise ValueError("ill-conditioned NS")
    fit=X@beta
    return dict(level_pct=float(beta[0]),slope_pct=float(beta[1]),curvature_pct=float(beta[2]),
                residual_bp=((y-fit)*100).tolist(),rmse_bp=float(np.sqrt(np.mean((y-fit)**2))*100),
                fitted_pct=fit.tolist(),decay_per_year=decay)

def pca(history):
    """PCA on prior contiguous changes, not level covariance; four benchmark YTMs.
    Sign orient PC1 toward positive sum, rest largest loading positive; PC2/3 names not forced."""
    y=np.asarray(history,float)
    if y.ndim!=2 or y.shape[0]<20 or y.shape[1]!=4:raise ValueError("PCA warmup")
    d=np.diff(y,axis=0)*100
    cov=np.cov(d,rowvar=False)
    v,Q=np.linalg.eigh(cov);idx=np.argsort(v)[::-1];v=np.maximum(v[idx],0);Q=Q[:,idx]
    if v.sum()<=1e-12:raise ValueError("PCA zero variance")
    for i in range(4):
        anchor=Q[:,i].sum() if i==0 else Q[np.argmax(np.abs(Q[:,i])),i]
        if anchor<0:Q[:,i]*=-1
    return dict(eigenvalues=v.tolist(),explained=(v/v.sum()).tolist(),loadings=Q.tolist(),
                covariance=cov.tolist())

def ar1(values):
    """Past-only discrete AR(1), no forced mean reversion if phi outside (0,1)."""
    x=np.asarray(values,float)
    if len(x)<20 or np.std(x,ddof=1)<=1e-9:return None
    a,b=x[:-1],x[1:];den=np.sum((a-a.mean())**2)
    if den<=1e-12:return None
    phi=float((a-a.mean())@(b-b.mean())/den)
    if not 0<phi<1:return None
    return dict(phi=phi,half_life_bars=-math.log(2)/math.log(phi))

def butterfly_weights(left,belly,right):
    if not left<belly<right:raise ValueError("ordered maturities required")
    return [-(right-belly)/(right-left),1.,-(belly-left)/(right-left)]

def empirical_beta(y3,y10):
    """Min-variance yield-change hedge: exposure to 3Y offsets 10Y."""
    a=np.diff(np.asarray(y3,float));b=np.diff(np.asarray(y10,float))
    if len(a)<20 or np.var(a,ddof=1)<=1e-12:return None
    return float(np.cov(a,b,ddof=1)[0,1]/np.var(a,ddof=1))
