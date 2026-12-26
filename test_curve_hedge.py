import copy,unittest
from datetime import timedelta,date
from test_basis_engine import sample,MASTER_DATA,BASE
from basis_rtd_collector import FIELDS,normalize,normalize_hedges
from single_bond_hedge import evaluate_single_bonds,benchmark_codes
from curve_hedge import analyze,optimize,score,residual,KEYS,interpolate
from order_ticket import build_ticket

def quote_fixture(contract="KTB3F2703"):
    x=sample(contract=contract); q=next(iter(x["bonds"].values()))
    x["future"].update(bid=104.37 if contract.startswith("KTB3") else 110.89,
                       ask=104.38 if contract.startswith("KTB3") else 110.90,bid_qty=1000,ask_qty=1000)
    for i,code in enumerate(("26-7","26-12","26-9","26-13")):
        x["bonds"][code]=dict(q,bid=3.4+.08*i+.01,ask=3.4+.08*i)
    return x

class CurveTests(unittest.TestCase):
    def test_benchmark_roll(self):
        self.assertEqual(benchmark_codes(MASTER_DATA,date(2026,12,27))["3y"],"26-12")
        self.assertEqual(benchmark_codes(MASTER_DATA,date(2027,3,10)),{})
    def test_nonbasket_hedge_and_full_basket_separate(self):
        x=quote_fixture()
        table=[list(FIELDS)]
        for code,q in x["bonds"].items():
            r=dict(q,contract=x["contract"],bond_code=code,spot_settlement=x["spot_settlement"])
            table.append([r.get(k) for k in FIELDS])
        self.assertIn("26-12",normalize_hedges(table,MASTER_DATA,BASE)[0]["bonds"])
        self.assertNotIn("26-12",normalize(table,MASTER_DATA,BASE)[0]["bonds"])
        r=evaluate_single_bonds(x,face_eok=50)
        self.assertEqual(next(b for b in r["rows"] if b["code"]=="26-12")["status"],"ok")
    def test_curve_risk_conservation_and_carry(self):
        x=quote_fixture(); r=evaluate_single_bonds(x,face_eok=50)
        cr=analyze(x,MASTER_DATA,r); v=cr["rows"]["26-9"]
        self.assertAlmostEqual(sum(cr["future_vector"]),r["future_bpv_per_contract"])
        self.assertAlmostEqual(sum(v["residual"]),next(b for b in r["rows"] if b["code"]=="26-9")["residual_bpv_krw"])
        self.assertGreater(v["gross_key_bpv"],abs(v["parallel_bpv"]))
        self.assertIsNotNone(v["curve_gap_bp"]);self.assertIsNotNone(v["forward_gap_bp"])
        self.assertEqual(cr["future_method"],"basket_forward_proxy")
    def test_missing_peers_risk_proxy(self):
        x=quote_fixture();x["bonds"]={"26-12":x["bonds"]["26-12"]}
        del x["bonds"]["26-12"]["repo_pct"]
        cr=analyze(x,MASTER_DATA,evaluate_single_bonds(x))
        self.assertEqual(cr["future_method"],"standard_proxy")
        self.assertIsNone(cr["rows"]["26-12"]["curve_gap_bp"])
        self.assertIsNone(cr["rows"]["26-12"]["forward_gap_bp"])
        self.assertIsNone(interpolate([(2,3),(3,4)],4))
    def test_dual_exact_optimizer(self):
        c=[5,7];h=[[2,0],[0,3]]
        r=optimize(c,h,10)
        brute=min(score(residual(c,h,[i,j])) for i in range(11) for j in range(11))
        self.assertEqual(score(r["residual"]),brute)
    def test_manual_ticket_gates(self):
        x=quote_fixture();r=evaluate_single_bonds(x,face_eok=50);cr=analyze(x,MASTER_DATA,r)
        b=next(b for b in r["rows"] if b["code"]=="26-12")
        q={x["contract"]:b["contracts_integer"]};v=cr["rows"]["26-12"]["residual"]
        limits={"max_face_eok":100,"max_total_futures":1000,"max_gross_key_bpv_krw":1e9,"max_stress_loss_krw":1e10}
        args=({x["contract"]:x},MASTER_DATA,x["contract"],"26-12",50,q,v,"buy_cash")
        t=build_ticket(*args,BASE.isoformat(),limits)
        self.assertEqual(t["status"],"DRAFT_ONLY_NOT_TRANSMITTED");self.assertEqual(t["legs"][1]["side"],"SELL")
        with self.assertRaises(ValueError):build_ticket(*args,(BASE+timedelta(seconds=4)).isoformat(),limits)
        x["bonds"]["26-12"]["ask_face"]=1
        with self.assertRaises(ValueError):build_ticket(*args,BASE.isoformat(),limits)

if __name__=="__main__":unittest.main()
