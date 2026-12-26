"""Snapshot aggressive-fill model. Not actual executable/guaranteed fills."""
from __future__ import annotations
import math

def ladder(row,tenor,side,top_price,top_size):
    """Accept complete 5-level valid book only; old logs safely fall back to L1."""
    try:
        x=tuple((float(row[f"{tenor}_{side}{i}_price"]),float(row[f"{tenor}_{side}{i}_qty"])) for i in range(1,6))
        if any(not math.isfinite(p) or not math.isfinite(q) or p<=0 or q<0 for p,q in x):return ()
        if abs(x[0][0]-top_price)>1e-8 or abs(x[0][1]-top_size)>1e-8:return ()
        if any((a[0]<=b[0] if side=="ask" else a[0]>=b[0]) for a,b in zip(x[1:],x[:-1])):return ()
        return x
    except (KeyError,ValueError,TypeError):return ()

def fill_price(q,quantity,depth_fraction=1.,max_levels=5):
    """VWAP for signed lots; floor displayed capacity after configured haircut."""
    if quantity==0:return (q.bid+q.ask)/2
    levels=(q.asks or ((q.ask,q.ask_size),)) if quantity>0 else (q.bids or ((q.bid,q.bid_size),))
    remain=abs(quantity);notional=0.
    for price,size in levels[:max_levels]:
        take=min(remain,math.floor(size*depth_fraction+1e-9))
        notional+=take*price;remain-=take
        if remain<=1e-9:return notional/abs(quantity)
    return None

def roundtrip_cross(q,quantity,depth_fraction=1.,max_levels=5):
    ask=fill_price(q,abs(quantity),depth_fraction,max_levels)
    bid=fill_price(q,-abs(quantity),depth_fraction,max_levels)
    return None if ask is None or bid is None else abs(quantity)*(ask-bid)*q.unit

def book_flow(q):
    """Weighted 5-level snapshot imbalance and microprice; no trader identity.
    Does not claim event-level order flow or predictability."""
    if not q.bids or not q.asks:return None
    weights=[1,.8,.6,.4,.2]
    b=sum(w*s for w,(_,s) in zip(weights,q.bids));a=sum(w*s for w,(_,s) in zip(weights,q.asks))
    top=q.bid_size+q.ask_size
    if b+a<=0 or top<=0:return None
    micro=(q.ask*q.bid_size+q.bid*q.ask_size)/top
    return dict(weighted_imbalance=(b-a)/(b+a),microprice_shift_ticks=(micro-(q.bid+q.ask)/2)/.01)

def adverse_flow(keys,qty,quotes,threshold):
    """Optional veto: if any nonzero futures leg has strong adverse weighted depth
    or missing verified full depth, block, not a forecast."""
    if threshold is None:return False
    for k,x in zip(keys,qty):
        if not x or quotes[k].kind!="future":continue
        flow=book_flow(quotes[k])
        if flow is None or (1 if x>0 else -1)*flow["weighted_imbalance"]<-threshold:return True
    return False
