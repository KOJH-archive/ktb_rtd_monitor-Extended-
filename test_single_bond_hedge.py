import unittest
from datetime import timedelta
from test_basis_engine import sample, MASTER_DATA, BASE
from basis_rtd_collector import FIELDS, normalize, normalize_hedges
from single_bond_hedge import evaluate_single_bonds, hedge_size, standard_yield, bpv
from basis_engine import standard_price

class SingleBondHedgeTests(unittest.TestCase):
    def test_standard_yield_and_bpv(self):
        self.assertAlmostEqual(standard_yield("3y", standard_price("3y",3.5)),3.5,places=9)
        self.assertAlmostEqual(bpv(lambda y: standard_price("3y",y),5),27540.63,delta=10)

    def test_single_cash_only(self):
        x=sample()
        x["bonds"]={"26-5":x["bonds"]["26-5"]}
        for k in ("repo_pct","funding_timestamp","funding_through"):
            del x["bonds"]["26-5"][k]
        r=evaluate_single_bonds(x,face_eok=50)
        b=r["rows"][0]
        self.assertEqual(b["status"],"ok")
        self.assertAlmostEqual(b["contracts_exact"],b["contracts_per_eok"]*50)
        self.assertLessEqual(abs(b["residual_bpv_krw"]),r["future_bpv_per_contract"]/2)
        self.assertEqual([i["status"] for i in r["rows"][1:]],["unavailable","unavailable"])

    def test_varied_maturities(self):
        r=evaluate_single_bonds(sample())
        b={i["code"]:i for i in r["rows"]}
        self.assertLess(b["25-10"]["cash_bpv_per_eok"],b["26-5"]["cash_bpv_per_eok"])
        self.assertLess(b["26-5"]["cash_bpv_per_eok"],b["26-9"]["cash_bpv_per_eok"])

    def test_hedge_residual_and_integer(self):
        r=hedge_size(25_000,30_000,50)
        self.assertEqual(r["contracts_integer"],42)
        self.assertEqual(r["residual_bpv_krw"],-10_000)
        self.assertEqual(hedge_size(12_000,30_000)["contracts_integer"],0)
        with self.assertRaises(ValueError): hedge_size(25_000,30_000,0)

    def test_independent_missing_stale_indicative(self):
        x=sample()
        x["bonds"]["26-5"]["timestamp"]=(BASE-timedelta(seconds=4)).isoformat()
        x["bonds"]["25-10"]["firm"]=False
        r=evaluate_single_bonds(x)
        self.assertEqual([i["status"] for i in r["rows"]],["unavailable","unavailable","ok"])
        x["future"]["firm"]=False
        with self.assertRaises(ValueError): evaluate_single_bonds(x)

    def test_quote_only_collector(self):
        x=sample()
        q=x["bonds"]["26-5"]
        row=dict(q,contract=x["contract"],bond_code="26-5",spot_settlement=x["spot_settlement"])
        for key in ("repo_pct","funding_timestamp","funding_through"): row[key]=None
        table=[list(FIELDS),[row.get(k) for k in FIELDS]]
        self.assertEqual(normalize(table,MASTER_DATA,BASE),[])
        out=normalize_hedges(table,MASTER_DATA,BASE)
        self.assertEqual(list(out[0]["bonds"]),["26-5"])
        out[0]["future"]=x["future"]
        self.assertEqual(evaluate_single_bonds(out[0])["rows"][0]["status"],"ok")

    def test_invalid_future_and_input(self):
        x=sample()
        for face in (0,-1,float("nan")):
            with self.assertRaises(ValueError):evaluate_single_bonds(x,face_eok=face)
        x["future"]["timestamp"]=(BASE+timedelta(seconds=1)).isoformat()
        with self.assertRaises(ValueError):evaluate_single_bonds(x)

if __name__=="__main__": unittest.main()
