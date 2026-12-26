"""Past-only dynamic and dual-futures hedge estimators; yield units bp."""
from __future__ import annotations
import numpy as np

def kalman_beta(history, xkey="f3y", ykey="f10y", process_var=.0001):
    """Random-walk beta on yield changes, no intercept. Estimate observation
    noise from initial half sample only; filtering includes only available history.
    The prior and process variance are research parameters, not calibrated forecasts."""
    y=np.asarray([[h[xkey],h[ykey]] for h in history],float)
    if len(y)<30 or not np.isfinite(y).all():return None
    d=np.diff(y,axis=0)*100
    init=d[:len(d)//2];x,z=init.T
    if x@x<1e-9:return None
    beta=float(x@z/(x@x)); noise=max(float(np.mean((z-beta*x)**2)),.0001)
    variance=1.
    for a,b in d[len(init):]:
        variance+=process_var
        k=variance*a/(a*a*variance+noise)
        beta+=k*(b-a*beta)
        variance=(1-k*a)**2*variance+k*k*noise
    if not .25<=beta<=4:return None
    return dict(beta=beta,standard_error=float(np.sqrt(variance)),observation_variance=noise)

def covariance(history,keys,decay=.97,shrink=.15):
    """EWMA of realized yield changes with diagonal shrinkage."""
    y=np.asarray([[h[k] for k in keys] for h in history],float)
    if len(y)<30 or not np.isfinite(y).all():return None
    d=np.diff(y,axis=0)*100
    w=decay**np.arange(len(d)-1,-1,-1);w/=w.sum()
    d-=w@d
    c=(d*w[:,None]).T@d
    c=(1-shrink)*c+shrink*np.diag(np.diag(c))
    return c if np.trace(c)>1e-9 else None

def dual_hedge(keys,quotes,history,cfg):
    """Choose signed integer f3/f10 positions for one fixed positive cash lot.
    Minimize EWMA variance with parallel/slope regularizers; enumerate bounded
    candidates with gross, parallel and independent-leg stress limits.
    Quantities may be zero, and opposite signs are allowed (slope hedge).
    """
    c=covariance(history,keys,cfg.ewma_decay,cfg.cov_shrinkage)
    if c is None:return None
    q=[quotes[k] for k in keys];b=np.array([z.bpv for z in q])
    lots=max(1,round(cfg.belly_bpv_krw/b[0]))
    scale=max(float(np.trace(c)/3),1e-6)
    maturity=np.array([z.maturity for z in q]);slope=(maturity-maturity[0])/7
    metric=c+scale*(cfg.parallel_penalty*np.ones((3,3))+cfg.slope_penalty*np.outer(slope,slope))
    limit=cfg.dual_contract_cap
    grid=np.arange(-limit,limit+1)
    a,z=np.meshgrid(grid,grid,indexing="ij")
    qtys=np.column_stack((np.full(a.size,lots),a.ravel(),z.ravel()))
    v=qtys*b
    gross=np.abs(v).sum(axis=1)
    valid=(np.abs(qtys[:,1:]).sum(axis=1)>0)&(gross<=cfg.max_gross_bpv_krw)&(np.abs(v.sum(axis=1))<=cfg.max_parallel_bpv_krw)&(5*gross<=cfg.max_stress_loss_krw)
    if not valid.any():return None
    qtys=qtys[valid];v=v[valid]
    obj=np.einsum("ij,jk,ik->i",v,metric,v)
    i=np.lexsort((qtys[:,2],qtys[:,1],np.abs(qtys[:,1:]).sum(axis=1),obj))[0]
    qty=qtys[i].tolist()
    v=b*np.asarray(qty)
    return dict(quantities=qty,estimated_bar_pnl_sd_krw=float(np.sqrt(max(0,v@c@v))),
                unhedged_bar_pnl_sd_krw=float(abs(v[0])*np.sqrt(c[0,0])),
                parallel_bpv=float(v.sum()),slope_bpv_per_7y=float(v@slope),
                covariance_bp2=c.tolist())
