import unittest
from datetime import datetime, timedelta, timezone
from desk_microstructure import completed_seconds, features, ofi, basis_screen, research_replay, curve_replay

T=datetime(2026,12,24,0,tzinfo=timezone.utc)

def row(s,qty=100,foreign=0,move=0):
    r={"timestamp_utc":(T+timedelta(seconds=s)).isoformat()}
    for t in ("3y","10y"):
        for i in range(1,6):
            r[f"{t}_bid{i}_price"]=round(105+move-(i-1)*.01,2)
            r[f"{t}_ask{i}_price"]=round(105+move+i*.01,2)
            r[f"{t}_bid{i}_qty"]=qty
            r[f"{t}_ask{i}_qty"]=100
        r[t+"_foreign_buy"]=foreign
        r[t+"_foreign_sell"]=0
    return r

class DeskTests(unittest.TestCase):
    def test_bucket_last_no_fill(self):
        z=list(completed_seconds([row(.1),row(.9,200),row(2.1),row(3)]))
        self.assertEqual(len(z),2)
        self.assertEqual(z[0][1]["3y_bid1_qty"],200)
        self.assertEqual((z[1][0]-z[0][0]).total_seconds(),2)

    def test_gap_and_sign(self):
        r=list(features([row(0),row(1,200),row(3),row(4)]))
        self.assertGreater(r[1]["3y_ofi_weighted"],0)
        self.assertIsNone(r[2]["3y_ofi_weighted"])
        self.assertNotEqual(r[2]["segment"],r[1]["segment"])
        self.assertIsNone(r[1]["3y_count_imbalance"])

    def test_invalid_and_duplicate(self):
        bad=row(1); bad["3y_bid2_price"]=bad["3y_bid1_price"]
        r=list(features([row(0),bad,row(2),row(3)]))
        self.assertEqual(len(r),2)
        self.assertIsNone(r[1]["3y_ofi1"])
        with self.assertRaises(ValueError):
            list(features([row(0),row(0)]))

    def test_ofi_rank_move(self):
        self.assertEqual(ofi(([(100,2)],[(101,3)]), ([(101,4)],[(102,5)])),[7])

    def test_foreign_surprise(self):
        rs=[row(i,foreign=i if i<=60 else 80+i-61) for i in range(63)]
        x=list(features(rs,{"3y":3,"10y":9}))
        self.assertIsNone(x[60]["3y_foreign_surprise"])
        self.assertEqual(x[61]["3y_foreign_surprise"],19)
        self.assertEqual(x[61]["foreign_curve_dv01"],114)

    def test_basis(self):
        x=basis_screen(future_bid=105.1,future_ask=105.12,
                       hedge_buy_equiv=105.05,hedge_sell_equiv=105.04,
                       extra_cost_points=.01,stress_reserve_points=.02)
        self.assertAlmostEqual(x["short_future_edge_points"],.02)
        self.assertLess(x["long_future_edge_points"],0)

    def test_replay_cost_and_gap(self):
        x=list(features([row(i,qty=200) for i in range(5)]))
        r=research_replay(x,"3y","3y_obi1",.1,1,.01)
        self.assertEqual(r["trades"],1)
        self.assertAlmostEqual(r["net_krw"],-20000)
        g=list(features([row(0,200),row(2,200),row(3,200),row(4,200)]))
        self.assertEqual(research_replay(g,"3y","3y_obi1",.1,1,0)["trades"],0)

    def test_curve_integer_hedge(self):
        x=list(features([row(i,qty=200) for i in range(5)]))
        for r in x: r["foreign_curve_z"]=3
        result=curve_replay(x,{"3y":30,"10y":88},2,1,.01)
        self.assertEqual(result["3y_contracts"],3)
        self.assertEqual(result["residual_dv01_krw_per_bp"],-2)
        self.assertAlmostEqual(result["net_krw"],-80000)

if __name__=="__main__":
    unittest.main()
