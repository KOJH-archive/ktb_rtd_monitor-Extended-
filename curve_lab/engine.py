"""Independent fixed-rule curve strategies. Paper portfolios are separate, not aggregated."""
from __future__ import annotations
from dataclasses import dataclass,asdict
from collections import deque
from math import floor,ceil,isfinite
from statistics import fmean,stdev
from datetime import date
import numpy as np
from basis_engine import KST
from curve_lab.feed import CASH,FUT
from curve_lab.models import butterfly_weights,empirical_beta,ar1,pca,bootstrap,nelson_siegel

SPECS={"3F10F_DV01":FUT,"3F10F_MINVAR":FUT,"2s3s5s_FLY":CASH[:3],"3s5s10s_FLY":CASH[1:],
       "C3_F3":("3y","f3y"),"C5_F3":("5y","f3y"),"C10_F10":("10y","f10y")}
@dataclass(frozen=True)
class Config:
    bar_seconds:int=30
    training_bars:int=120
    entry_z:float=2.
    exit_z:float=.5
    confirm_bars:int=2
    min_hold_bars:int=4
    max_hold_bars:int=40
    cooldown_bars:int=4
    max_half_life_bars:float=40.
    futures_10y_contracts:int=3
    belly_bpv_krw:float=100000.
    cash_lot_krw:int=100000000
    max_gross_bpv_krw:float=1000000.
    max_parallel_bpv_krw:float=40000.
    max_stress_loss_krw:float=3000000.
    stop_loss_krw:float=500000.
    cost_multiple:float=1.5
    futures_roundtrip_fee_krw:float|None=None
    cash_roundtrip_fee_per_eok_krw:float|None=None
    package_reserve_krw:float|None=None
    def __post_init__(self):
        for k in ("bar_seconds","training_bars","confirm_bars","min_hold_bars","max_hold_bars","cooldown_bars","futures_10y_contracts","cash_lot_krw"):
            v=getattr(self,k)
            if isinstance(v,bool) or not isinstance(v,int) or v<1:raise ValueError(k)
        if not 20<=self.training_bars<=2000 or not 5<=self.bar_seconds<=300 or self.min_hold_bars>=self.max_hold_bars:raise ValueError("invalid time windows")
        for k in ("entry_z","exit_z","max_half_life_bars","belly_bpv_krw","max_gross_bpv_krw","max_parallel_bpv_krw","max_stress_loss_krw","stop_loss_krw","cost_multiple"):
            v=getattr(self,k)
            if isinstance(v,bool) or not isinstance(v,(float,int)) or not isfinite(v) or v<=0:raise ValueError(k)
        if self.exit_z>=self.entry_z or self.cost_multiple<1:raise ValueError("invalid thresholds")
        for k in ("futures_roundtrip_fee_krw","cash_roundtrip_fee_per_eok_krw","package_reserve_krw"):
            v=getattr(self,k)
            if v is not None and (isinstance(v,bool) or not isinstance(v,(float,int)) or not isfinite(v) or v<0):raise ValueError(k)

def quantities(name,q,hist,cfg):
    keys=SPECS[name]
    if name.startswith("3F"):
        b=1.
        if name.endswith("MINVAR"):
            b=empirical_beta([h[keys[0]] for h in hist],[h[keys[1]] for h in hist])
            if b is None or not .25<=b<=4:return None
        n10=cfg.futures_10y_contracts
        n3=max(1,round(n10*q[keys[1]].bpv/q[keys[0]].bpv*b))
        return [-n3,n10]
    if name.startswith("C"):
        cash,fut=(q[k] for k in keys)
        lots=max(1,round(cfg.belly_bpv_krw/cash.bpv))
        return [lots,-max(1,round(lots*cash.bpv/fut.bpv))]
    a,b,c=[q[k] for k in keys];w=butterfly_weights(a.maturity,b.maturity,c.maturity)
    belly=max(1,round(cfg.belly_bpv_krw/b.bpv))
    raw=[w[0]*belly*b.bpv/a.bpv,w[2]*belly*b.bpv/c.bpv]
    # Quantize wings jointly, minimizing level/slope error near continuous quantities.
    options=[]
    for left in {min(-1,floor(raw[0])),min(-1,ceil(raw[0]))}:
        for right in {min(-1,floor(raw[1])),min(-1,ceil(raw[1]))}:
            exp=[left*a.bpv,belly*b.bpv,right*c.bpv]
            slope=sum(e*(x.maturity-b.maturity) for e,x in zip(exp,(a,b,c)))
            options.append((sum(exp)**2+(slope/(c.maturity-a.maturity))**2,[left,belly,right]))
    return min(options)[1]

def risk(keys,qty,q,factors=None):
    v=[n*q[k].bpv for k,n in zip(keys,qty)]
    # approximate node exposure on benchmark-YTM grid (not true cross-instrument KRD).
    nv=[0.,0.,0.,0.]
    for k,x in zip(keys,v):nv[CASH.index(k[1:] if k.startswith("f") else k)]+=x
    stress=[-sum(v)*10,-sum(x*max(-5,min(5,(q[k].maturity-3)*5/7)) for k,x in zip(keys,v)),
            -sum(x*(5 if k in ("3y","5y","f3y") else -5) for k,x in zip(keys,v))]
    return dict(signed_bpv=v,parallel_bpv=sum(v),gross_bpv=sum(abs(x) for x in v),
                stresses_krw=dict(parallel_up_10bp=stress[0],steepening=stress[1],belly_twist=stress[2]),worst_symmetric_independent_5bp=5*sum(abs(x) for x in v),
                pca_exposure_krw_per_factor_bp=None if factors is None else (np.asarray(nv)@np.asarray(factors["loadings"])).tolist())

def within(r,cfg):return r["gross_bpv"]<=cfg.max_gross_bpv_krw and abs(r["parallel_bpv"])<=cfg.max_parallel_bpv_krw and r["worst_symmetric_independent_5bp"]<=cfg.max_stress_loss_krw
def cost(keys,qty,q,cfg):
    if cfg.package_reserve_krw is None:return None
    fee=cfg.package_reserve_krw
    for k,x in zip(keys,qty):
        z=q[k];f=cfg.futures_roundtrip_fee_krw if z.kind=="future" else cfg.cash_roundtrip_fee_per_eok_krw
        if f is None:return None
        fee+=abs(x)*f*(1 if z.kind=="future" else z.unit*100/1e8)
    cross=sum(abs(x)*(q[k].ask-q[k].bid)*q[k].unit for k,x in zip(keys,qty))
    return dict(crossing_krw=cross,extra_krw=fee,total_krw=cross+fee)

def size_ok(keys,qty,q,exit=False):
    for k,x in zip(keys,qty):
        z=q[k]; side=-x if exit else x
        if abs(x)>(z.ask_size if side>0 else z.bid_size):return False
        if not exit and x<0 and z.kind=="cash" and -x>z.borrow_size:return False
    return True

def spread(y,w,keys):return sum(y[k]*100*x for k,x in zip(keys,w))
def pnl(entry,q,keys,qty,extra):
    return sum(x*(q[k].bid-entry[k].ask)*q[k].unit if x>0 else -x*(entry[k].bid-q[k].ask)*q[k].unit
               for k,x in zip(keys,qty))-extra

class Strategy:
    def __init__(self,name,cfg):
        self.name=name;self.keys=SPECS[name];self.cfg=cfg;self.history=deque(maxlen=cfg.training_bars)
        self.identity=None;self.bucket=None;self.confirm=0;self.side=0;self.pending=None;self.position=None
        self.cooldown=-1;self.blocked=False;self.trades=[];self.latest={};self.exit_pending=None
    def invalidate(self,reason):
        if self.position:
            self.trades.append(dict(status="unresolved",reason=reason,entry_time=self.position["time"].isoformat(),
                                    quantities=self.position["qty"]))
            self.blocked=True
        self.history.clear();self.position=None;self.pending=None;self.exit_pending=None;self.confirm=0;self.side=0
    def update(self,bar,factors=None):
        cfg=self.cfg;k=self.keys;q=bar["quotes"];i=bar["bucket"];t=bar["timestamp"];available=bar["available_at"]
        if self.bucket is not None and i<=self.bucket:raise ValueError("duplicate bar")
        gap=self.bucket is not None and i!=self.bucket+1;self.bucket=i
        valid=all(x in q for x in k)
        ident=(t.astimezone(KST).date(),tuple((q[x].code,q[x].settlement) for x in k)) if valid else None
        if gap or not valid or (self.identity is not None and ident!=self.identity):
            self.invalidate("gap_or_roll_or_quote_missing")
        self.identity=ident
        self.latest=dict(strategy=self.name,status="blocked_unresolved" if self.blocked else "data_unavailable",time=t.isoformat())
        if not valid or self.blocked:return
        if not all(q[x].verified for x in k):
            self.invalidate("unverified_quote");self.latest["status"]="unverified_quote";return
        ys={x:q[x].y for x in k}
        if self.position:
            p=self.position
            if t>p["signal_available"] and self.exit_pending:
                if t<=self.exit_pending["available"]:return
                if not size_ok(k,p["qty"],q,exit=True):
                    self.invalidate("exit_size");self.latest["status"]="blocked_unresolved";return
                cash=pnl(p["entry"],q,k,p["qty"],p["extra"])
                self.trades.append(dict(status="closed",reason=self.exit_pending["reason"],entry_time=p["time"].isoformat(),
                                        exit_time=t.isoformat(),quantities=p["qty"],net_krw=cash,
                                        extra_krw=p["extra"],legs=[dict(key=x,code=q[x].code,quantity=n,
                                         entry_price=p["entry"][x].ask if n>0 else p["entry"][x].bid,
                                         exit_price=q[x].bid if n>0 else q[x].ask) for x,n in zip(k,p["qty"])]))
                self.position=None;self.exit_pending=None;self.cooldown=i+cfg.cooldown_bars;self.confirm=0;self.side=0
                self.latest["status"]="cooldown"
            else:
                mark=pnl(p["entry"],q,k,p["qty"],p["extra"])
                distance=p["side"]*(spread(ys,p["w"],k)-p["target"])
                held=i-p["bar"]
                reason="stop" if mark<=-cfg.stop_loss_krw else "timeout" if held>=cfg.max_hold_bars else "target" if held>=cfg.min_hold_bars and distance<=0 else None
                if reason:self.exit_pending=dict(available=available,reason=reason)
                self.latest.update(status="exit_pending" if reason else "paper_open",quantities=p["qty"],mark_net_krw=mark,
                                   target_distance_krw=distance,held_bars=held,exit_reason=reason)
        elif self.pending:
            p=self.pending;self.pending=None
            r=risk(k,p["qty"],q,factors);c=cost(k,p["qty"],q,cfg)
            current=spread(ys,p["w"],k)
            gap_to_target=p["side"]*(current-p["target"])
            if t>p["available"] and c is not None and within(r,cfg) and size_ok(k,p["qty"],q) and gap_to_target>=cfg.cost_multiple*c["total_krw"] and p["side"]*(current-p["mean"])>=cfg.entry_z*p["sd"]:
                self.position=dict(qty=p["qty"],entry={x:q[x] for x in k},time=t,bar=i,
                                   side=p["side"],w=p["w"],target=p["target"],extra=c["extra_krw"],signal_available=p["available"])
                self.latest.update(status="paper_open",quantities=p["qty"],target_distance_krw=gap_to_target,stats=r,cost=c)
            else:self.latest["status"]="entry_canceled";self.cooldown=i+cfg.cooldown_bars
            self.confirm=0;self.side=0
        elif len(self.history)<cfg.training_bars:
            self.latest.update(status="warmup",samples=len(self.history),required=cfg.training_bars)
        elif i<self.cooldown:self.latest["status"]="cooldown"
        else:
            qty=quantities(self.name,q,self.history,cfg)
            if qty is not None:
                w=[n*q[x].bpv for x,n in zip(k,qty)]
                hist=[spread(y,w,k) for y in self.history]
                mean=fmean(hist);sd=stdev(hist)
                if sd>1e-6:
                    current=spread(ys,w,k);z=(current-mean)/sd;side=1 if z>0 else -1
                    lots=[side*x for x in qty];r=risk(k,lots,q,factors);c=cost(k,lots,q,cfg);half=ar1(hist)
                    target=mean+side*cfg.exit_z*sd;distance=side*(current-target)
                    self.latest.update(status="watch",z=z,half_life_minutes=None if half is None else half["half_life_bars"]*cfg.bar_seconds/60,
                                       quantities=lots,legs=[dict(key=x,code=q[x].code,quantity=n,kind=q[x].kind,
                                                                 face_krw=abs(n)*q[x].unit*100 if q[x].kind=="cash" else None,
                                                                 limit=q[x].ask if n>0 else q[x].bid,verified=q[x].verified)
                                                            for x,n in zip(k,lots)],
                                       stats=r,cost=c,raw_target_distance_krw=distance,
                                       net_target_distance_krw=None if c is None else distance-c["total_krw"])
                    blockers=[]
                    if abs(z)<cfg.entry_z:blockers.append("below_entry_z")
                    if half is None or not 1<=half["half_life_bars"]<=cfg.max_half_life_bars:blockers.append("half_life")
                    if not within(r,cfg):blockers.append("risk_limit")
                    if c is None:blockers.append("cost_unconfigured")
                    elif distance<cfg.cost_multiple*c["total_krw"]:blockers.append("cost_margin")
                    if not size_ok(k,lots,q):blockers.append("size_or_borrow")
                    self.latest["blockers"]=blockers
                    self.latest["bpv_weighted_gap_bp"]=(current-mean)/sum(abs(x) for x in w)
                    ok=not blockers
                    if ok:
                        signature=(side,tuple(lots))
                        self.confirm=self.confirm+1 if self.side==signature else 1;self.side=signature
                        self.latest.update(status="confirming",confirmation=self.confirm)
                        if self.confirm>=cfg.confirm_bars:
                            self.pending=dict(qty=lots,side=side,w=w,target=target,mean=mean,sd=sd,available=available)
                            self.latest["status"]="candidate_next_bar"
                    else:
                        self.confirm=0;self.side=0
                        self.latest["status"]="cost_unconfigured" if c is None else "watch"
                else:self.confirm=0;self.side=0
            else:self.confirm=0;self.side=0
        self.history.append(ys)
    def summary(self):
        closed=[r for r in self.trades if r["status"]=="closed"]
        pnls=[r["net_krw"] for r in closed];equity=peak=drawdown=0.
        for cash in pnls:
            equity+=cash;peak=max(peak,equity);drawdown=max(drawdown,peak-equity)
        return dict(closed=len(closed),win_rate=None if not closed else sum(x>0 for x in pnls)/len(closed),
                    max_closed_drawdown_krw=drawdown,unresolved=sum(r["status"]!="closed" for r in self.trades),
                    open_at_end=int(self.position is not None),net_closed_krw=sum(x["net_krw"] for x in closed))

class Lab:
    def __init__(self,cfg):
        self.cfg=cfg;self.strategies={k:Strategy(k,cfg) for k in SPECS}
        self.curve_history=deque(maxlen=cfg.training_bars);self.prev=None;self.identity=None;self.latest={}
    def update(self,bar):
        q=bar["quotes"];idx=bar["bucket"];t=bar["timestamp"]
        full=all(k in q for k in CASH)
        identity=tuple((q[k].code,q[k].settlement) for k in CASH) if full else None
        if not full or self.prev is None or idx!=self.prev+1 or identity!=self.identity:self.curve_history.clear()
        self.prev=idx;self.identity=identity;factors=None;curve=None
        if full:
            try:
                curve=bootstrap([(q[k].bond,date.fromisoformat(q[k].settlement),(q[k].bid+q[k].ask)/2) for k in CASH])
                curve["nelson_siegel"]=nelson_siegel(curve["maturities"],curve["zero_pct"])
            except (ValueError,TypeError,np.linalg.LinAlgError):curve=None
            if len(self.curve_history)>=self.cfg.training_bars:
                try:factors=pca(self.curve_history)
                except (ValueError,np.linalg.LinAlgError):pass
            self.curve_history.append([q[k].y for k in CASH])
        for s in self.strategies.values():s.update(bar,factors)
        self.latest=dict(timestamp=t.isoformat(),available_at=bar["available_at"].isoformat(),
                         curve=curve,pca=factors,quotes={k:{"code":v.code,"yield_pct":v.y,"bpv_krw":v.bpv,"verified":v.verified} for k,v in q.items()},
                         strategies=[s.latest for s in self.strategies.values()])
        return self.latest
    def report(self):return dict(config=asdict(self.cfg),latest=self.latest,
        strategies={k:{"summary":s.summary(),"trades":s.trades} for k,s in self.strategies.items()},
        disclaimer="Separate hypothetical strategy books; no orders; unresolved and open marks excluded from closed P&L.")
