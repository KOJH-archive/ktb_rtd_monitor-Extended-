"""Separate actual-basket RP fair price and single-bond curve/carry decomposition."""
from __future__ import annotations
from basis_engine import evaluate,bind_future,age,day,n,forward_dirty,yield_from_dirty
from single_bond_hedge import standard_yield

def basket_metrics(bundle,row,base,archive,now):
    # Local import avoids module cycle. evaluate validates every basket quote,
    # source freshness, term financing and exact contract identity.
    from curve_lab.feed import master_for_bundle
    try:
        m=master_for_bundle(base,bundle,archive)
        spec=m["contracts"][bundle["contract"]]
        snap=bind_future({**bundle,"bonds":{k:bundle["bonds"][k] for k in spec["bonds"]}},row,m)
        r=evaluate(snap,m)
        return dict(status="available",contract=r["contract"],fixing_date=spec["fixing_date"],
                    settlement_date=spec["settlement_date"],fair=r["fair"],
                    fair_yield_pct=standard_yield(r["tenor"],r["fair"]),
                    lower=r["lower"],upper=r["upper"],basis_ticks=r["basis_mid"]/.01,
                    short_edge_ticks_before_fees=r["short_edge_ticks"],
                    long_edge_ticks_before_fees=r["long_edge_ticks"],
                    repo_by_bond={x["code"]:x["repo_pct"] for x in r["detail"]},
                    hedge_face_by_bond={x["code"]:x["hedge_face"] for x in r["detail"]},
                    basket_components=[dict(bond=m["bonds"][x["code"]],dirty=x["spot_mid"],
                                            hedge_face=x["hedge_face"],settlement=r["spot_settlement"]) for x in r["detail"]])
    except (ValueError,KeyError,TypeError,OSError,OverflowError) as exc:
        return dict(status="unavailable",reason=str(exc))

def cash_basis(cash,future,now):
    """Spot gap + carry = forward gap = curve difference + basket residual.
    Indicative mid carry, not a single-bond lock; direction-specific forward yields."""
    try:
        b=future.basis
        if not b or b["status"]!="available":raise ValueError("basket RP valuation unavailable")
        q=cash.funding
        if not q:raise ValueError("cash funding unavailable")
        age(now,q["funding_timestamp"],3600)
        if day(q["funding_through"])<day(b["settlement_date"]):raise ValueError("insufficient term funding")
        spot=day(cash.settlement);fix=day(b["fixing_date"])
        h=n(q["haircut_fraction"],0,1)
        long=(1-h)*n(q["repo_pct"],-20,100)+h*n(q["haircut_funding_pct"],-20,100)
        short=n(q["short_proceeds_pct"],-20,100)-n(q["borrow_fee_pct"],0,100)
        reinvest=n(q["reinvest_pct"],-20,100)
        def fy(price,rate):return yield_from_dirty(cash.bond,fix,forward_dirty(cash.bond,spot,fix,price,rate,reinvest))
        forward=fy((cash.bid+cash.ask)/2,(long+short)/2)
        return dict(status="available",cash_code=cash.code,future_code=future.code,repo_pct=q["repo_pct"],
                    cash_spot_yield_pct=cash.y,cash_forward_yield_pct=forward,
                    long_forward_yield_pct=fy(cash.ask,long),short_forward_yield_pct=fy(cash.bid,short),
                    raw_spot_gap_bp=(cash.y-future.y)*100,carry_shift_bp=(forward-cash.y)*100,
                    forward_gap_bp=(forward-future.y)*100,curve_mismatch_bp=(forward-b["fair_yield_pct"])*100,
                    basket_residual_bp=(b["fair_yield_pct"]-future.y)*100)
    except (ValueError,KeyError,TypeError,OverflowError) as exc:return dict(status="unavailable",reason=str(exc))
