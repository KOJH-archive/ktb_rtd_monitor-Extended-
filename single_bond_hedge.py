"""Standalone cash bond versus KTB future parallel-yield BPV sizing.

Amounts are nominal face (KRW), not market value. No full-basket dependency,
RP dependency, execution authorization, or claim of basis convergence.
"""
from __future__ import annotations
import math
from basis_engine import (FACE, MULT, KST, age, day, dt, n, prices,
                          dirty_from_yield, yield_from_dirty, standard_price, load_master)

def benchmark_codes(master, asof):
    """Explicit dated mapping: never silently keep expired benchmark aliases."""
    matches = [x for x in master.get("benchmark_sets", [])
               if day(x["effective"]) <= asof < day(x["review_before"])]
    if len(matches) > 1:
        raise ValueError("overlapping benchmark definitions")
    return dict(matches[0]["codes"]) if matches else {}


def eligible_codes(master, contract, asof):
    return list(dict.fromkeys(master["contracts"][contract]["bonds"] +
                              list(benchmark_codes(master, asof).values())))


BP = 0.01  # yield in percent units


def standard_yield(tenor, price):
    price = n(price, .0001)
    lo, hi = -49.9, 99.9
    if not standard_price(tenor, hi) <= price <= standard_price(tenor, lo):
        raise ValueError("future price outside yield solver range")
    for _ in range(48):
        mid = (lo + hi) / 2
        if standard_price(tenor, mid) > price:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def bpv(price_at_yield, y, face=FACE):
    """Symmetric +/-1bp repricing, KRW per bp (positive for long bonds)."""
    y = n(y, -49.9, 99.9)
    result = (price_at_yield(y - BP) - price_at_yield(y + BP)) / 2 * n(face, 0) / 100
    if not math.isfinite(result) or result <= 0:
        raise ValueError("invalid BPV")
    return result


def hedge_size(cash_bpv_per_eok, future_bpv, face_eok=1):
    cash = n(cash_bpv_per_eok, .000001) * n(face_eok, .000001, 1e6)
    future = n(future_bpv, .000001)
    exact = cash / future
    whole = math.floor(exact + .5)
    return dict(contracts_exact=exact, contracts_integer=whole,
                residual_bpv_krw=cash - whole * future,
                cash_bpv_total=cash)


def evaluate_single_bonds(snapshot, master=None, face_eok=1, quote_max_age=3):
    """One independent hedge per cash bond. Missing/invalid peers do not block.
    Future implied yield is from actual mid, not the cash-basket average.
    Residual is for long cash / short futures; reverse both signs for reverse trade.
    """
    master = load_master() if master is None else master
    now = dt(snapshot["timestamp"])
    contract = snapshot["contract"]
    c = master["contracts"][contract]
    local = now.astimezone(KST).date()
    spot = day(snapshot["spot_settlement"])
    if not day(c["listed"]) <= local < day(c["fixing_date"]) or not local <= spot < day(c["fixing_date"]):
        raise ValueError("invalid active contract / spot settlement")
    face_eok = n(face_eok, .000001, 1e6)
    qt = n(quote_max_age, .001)
    f = snapshot["future"]
    age(now, f["timestamp"], qt)
    if f["firm"] is not True:
        raise ValueError("indicative futures quote")
    bid, ask = n(f["bid"], .0001), n(f["ask"], .0001)
    if bid >= ask:
        raise ValueError("crossed/locked futures")
    y = standard_yield(c["tenor"], (bid + ask) / 2)
    fbpv = bpv(lambda rate: standard_price(c["tenor"], rate), y)
    rows = []
    benchmarks = benchmark_codes(master, local)
    if master.get("benchmark_mode")=="auto_active" and snapshot.get("benchmark_version")!=master.get("benchmark_version"):
        raise ValueError("benchmark rollover version mismatch; await new quotes")
    for code in eligible_codes(master, contract, local):
        try:
            bond = master["bonds"][code]
            q = snapshot["bonds"][code]
            age(now, q["timestamp"], qt)
            if abs((dt(q["timestamp"])-dt(f["timestamp"])).total_seconds()) > qt:
                raise ValueError("cash/futures timestamp skew")
            if q["firm"] is not True:
                raise ValueError("indicative cash quote")
            b, a = prices(bond, spot, q)
            cy = yield_from_dirty(bond, spot, (b + a) / 2)
            cbpv = bpv(lambda rate: dirty_from_yield(bond, spot, rate), cy)
            size = hedge_size(cbpv, fbpv, face_eok)
            rows.append(dict(code=code, status="ok", benchmark=next((k for k,v in benchmarks.items() if v==code), None),
                             yield_pct=cy, cash_bpv_per_eok=cbpv,
                             contracts_per_eok=cbpv/fbpv, **size))
        except (KeyError, ValueError, TypeError, OverflowError) as exc:
            rows.append(dict(code=code, status="unavailable", reason=str(exc)))
    return dict(contract=contract, face_eok=face_eok, future_yield_pct=y,
                future_bpv_per_contract=fbpv, rows=rows)
