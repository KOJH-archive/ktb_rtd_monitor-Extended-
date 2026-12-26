"""Fresh size-checked manual RFQ/order draft; intentionally no broker submission."""
from __future__ import annotations
import math, uuid
from datetime import timedelta
from basis_engine import n,dt,age,prices,day,FACE
from curve_hedge import risk_measure

def build_ticket(snapshots,master,cash_contract,code,face_eok,quantities,residual,side,now,limits):
    now=dt(now)
    if side not in ("buy_cash","sell_cash"):raise ValueError("invalid direction")
    face=n(face_eok,.000001)*FACE
    if face>n(limits["max_face_eok"],.000001)*FACE:raise ValueError("face limit")
    if not quantities or any(isinstance(q,bool) or not isinstance(q,int) or q<0 for q in quantities.values()):
        raise ValueError("integer nonnegative futures quantity required")
    if not 0<sum(quantities.values())<=n(limits["max_total_futures"],1):raise ValueError("futures quantity limit")
    risk=risk_measure(residual)
    if risk["gross_key_bpv"]>n(limits["max_gross_key_bpv_krw"],0):raise ValueError("key-rate risk limit")
    if abs(risk["worst_independent_5bp"])>n(limits["max_stress_loss_krw"],0):raise ValueError("stress limit")
    cash=snapshots[cash_contract];q=cash["bonds"][code];bond=master["bonds"][code]
    if q["firm"] is not True:raise ValueError("cash quote not firm")
    age(now,cash["timestamp"],3); age(now,q["timestamp"],3)
    b,a=prices(bond,day(cash["spot_settlement"]),q)
    buy=side=="buy_cash"
    if face>n(q["ask_face" if buy else "bid_face"],0):raise ValueError("cash available size insufficient")
    if not buy and face>n(q["borrow_face"],0):raise ValueError("borrow availability insufficient")
    legs=[dict(instrument="cash_bond",code=code,isin=bond["isin"],side="BUY" if buy else "SELL",
               face_krw=face,limit=q["ask" if buy else "bid"],quote_kind=q["quote_kind"],
               dirty_price=a if buy else b,spot_settlement=cash["spot_settlement"],source_timestamp=q["timestamp"])]
    for contract,qty in quantities.items():
        if not qty:continue
        snap=snapshots[contract];f=snap["future"]
        age(now,snap["timestamp"],3);age(now,f["timestamp"],3)
        if f["firm"] is not True or snap["spot_settlement"]!=cash["spot_settlement"]:raise ValueError("future not firm / settlement mismatch")
        if n(f["bid"],.0001)>=n(f["ask"],.0001):raise ValueError("crossed future")
        if qty>n(f["bid_qty" if buy else "ask_qty"],0):raise ValueError("futures top-of-book size insufficient")
        if abs((dt(q["timestamp"])-dt(f["timestamp"])).total_seconds())>3:raise ValueError("cash/future skew")
        legs.append(dict(instrument="future",contract=contract,side="SELL" if buy else "BUY",contracts=qty,
                         limit=f["bid" if buy else "ask"],source_timestamp=f["timestamp"]))
    # Source-age-based expiry, not an instruction to transmit.
    valid_until=min(dt(x["source_timestamp"]) for x in legs)+timedelta(seconds=3)
    return dict(ticket_id=str(uuid.uuid4()),created_at=now.isoformat(),valid_until=valid_until.isoformat(),
                status="DRAFT_ONLY_NOT_TRANSMITTED",legs=legs,
                residual_key_bpv=[x if buy else -x for x in residual],
                risk=risk_measure([x if buy else -x for x in residual]),
                warnings=["Not executable without broker authorization, limits and fresh re-quote",
                          "Cash/futures legs are not atomic; partial fill and funding risk remain",
                          "Key-rate model is a proxy; no locked profit claim"])
