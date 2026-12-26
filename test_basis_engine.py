import copy
import unittest
from datetime import date, datetime, timedelta, timezone
from basis_engine import *
from basis_backtest import replay, joined
from basis_rtd_collector import FIELDS, normalize
from basis_settlement import settlement_result

MASTER_DATA=load_master()
BASE=datetime(2026,12,24,1,tzinfo=timezone.utc)

def sample(t=0, contract="KTB3F2703"):
    stamp=(BASE+timedelta(seconds=t)).isoformat()
    c=MASTER_DATA["contracts"][contract]
    return {"timestamp":stamp,"contract":contract,"spot_settlement":"2026-12-24",
            "future":{"timestamp":stamp,"bid":120.,"ask":120.01,"bid_qty":10,"ask_qty":10,"firm":True},
            "bonds":{code:{"timestamp":stamp,"funding_timestamp":stamp,"funding_through":c["settlement_date"],
                            "quote_kind":"yield_pct","bid":3.51,"ask":3.50,"bid_face":1e10,"ask_face":1e10,
                            "borrow_face":1e10,"firm":True,"repo_pct":3.1,"haircut_fraction":.02,
                            "haircut_funding_pct":4.,"short_proceeds_pct":3.0,"borrow_fee_pct":.1,
                            "reinvest_pct":3.0} for code in c["bonds"]}}

class BasisTests(unittest.TestCase):
    def test_par(self):
        b={"coupon_pct":5,"maturity":"2030-12-10"}
        self.assertAlmostEqual(dirty_from_yield(b,date(2026,12,10),5),100)
        self.assertAlmostEqual(standard_price("10y",5),100)
    def test_round_trip(self):
        b=MASTER_DATA["bonds"]["26-5"]; d=date(2026,12,24)
        self.assertAlmostEqual(yield_from_dirty(b,d,dirty_from_yield(b,d,3.234)),3.234,places=9)
        self.assertGreater(ai(b,d),0)
    def test_coupon_deduction(self):
        b={"coupon_pct":4,"maturity":"2029-06-10"}
        self.assertAlmostEqual(forward_dirty(b,date(2026,12,9),date(2026,12,10),102,0,0),100)
    def test_actual_baskets_and_bounds(self):
        for c in MASTER_DATA["contracts"]:
            raw=sample(contract=c)
            if c.endswith("2612"):
                raw["timestamp"]="2026-12-14T01:00:00+00:00"; raw["spot_settlement"]="2026-12-14"
                raw["future"]["timestamp"]=raw["timestamp"]
                for b in raw["bonds"].values(): b["timestamp"]=b["funding_timestamp"]=raw["timestamp"]
            x=evaluate(raw)
            self.assertGreaterEqual(x["upper"],x["lower"])
            self.assertGreater(x["short_capacity"],0)
            self.assertTrue(all(b["hedge_face"]>0 for b in x["detail"]))
    def test_gate(self):
        for field,value in (("firm",False),("timestamp",(BASE-timedelta(seconds=10)).isoformat()),
                            ("funding_through","2026-12-25")):
            x=sample();x["bonds"]["26-5"][field]=value
            with self.assertRaises(ValueError): evaluate(x)
        x=sample();x["bonds"].pop("26-5")
        with self.assertRaises(ValueError):evaluate(x)
    def test_explicit_contract(self):
        x=sample();row={"timestamp_utc":x["timestamp"],"3y_contract":"KTB3F2706"}
        with self.assertRaises(ValueError):bind_future(x,row,MASTER_DATA)
    def test_repo_sensitivity(self):
        x=sample();base=evaluate(x)
        for b in x["bonds"].values():b["repo_pct"]+=1
        self.assertGreater(evaluate(x)["upper"],base["upper"])
    def test_borrow_capacity(self):
        x=sample();x["bonds"]["26-5"]["borrow_face"]=0
        self.assertEqual(evaluate(x)["long_capacity"],0)
    def test_paper_replay(self):
        rows=[sample(i) for i in range(5)]
        # prices static, so both legs' spread plus explicit cost lose money
        trades,s=replay(rows,MASTER_DATA,horizon=1,cost_ticks=1,reserve_ticks=1,min_edge_ticks=0)
        self.assertGreaterEqual(s["closed"],1)
        self.assertLess(s["closed_net_krw"],0)
    def test_unresolved_gap(self):
        rows=[sample(0),sample(1),sample(10),sample(11)]
        _,s=replay(rows,MASTER_DATA,horizon=1,cost_ticks=1,reserve_ticks=1,min_edge_ticks=0)
        self.assertEqual(s["unresolved"],1);self.assertEqual(s["closed"],0)
    def test_excel_normalize(self):
        x=sample()
        table=[list(FIELDS)]
        for code,q in x["bonds"].items():
            r=dict(q,contract=x["contract"],bond_code=code,spot_settlement=x["spot_settlement"])
            table.append([r[k] for k in FIELDS])
        out=normalize(table,MASTER_DATA,BASE)
        self.assertEqual(out[0]["bonds"].keys(),x["bonds"].keys())
        self.assertEqual(normalize(table[:-1],MASTER_DATA,BASE),[])
    def test_settlement_real_final_required(self):
        e=sample()
        t="2027-03-17T01:00:00+00:00"
        final={"contract":e["contract"],"timestamp":t,"cash_settlement_date":"2027-03-17",
               "official_final_price":106.2,"final_price_timestamp":"2027-03-16T04:00:00+00:00",
               "official_source":"SYNTHETIC_TEST_ONLY","official_verified":True,
               "bonds":{code:dict(q,timestamp=t) for code,q in e["bonds"].items()}}
        r=settlement_result(e,final,"short_future",MASTER_DATA,cost_ticks=1,margin_cost_krw=100)
        self.assertAlmostEqual(r["futures_krw"],(120-106.2)*1e6)
        self.assertAlmostEqual(r["net_krw"],r["futures_krw"]+r["cash_including_model_carry_krw"]-10100)
        final["official_verified"]=False
        with self.assertRaises(ValueError):
            settlement_result(e,final,"short_future",MASTER_DATA,cost_ticks=1,margin_cost_krw=0)
    def test_no_lookahead(self):
        c=sample(2);r={"timestamp_utc":sample(1)["timestamp"],
                       "3y_contract":c["contract"]}
        self.assertTrue(all("bonds" not in x for x in joined([c],[r],MASTER_DATA)))

if __name__=="__main__":unittest.main()
