"""Synthetic deterministic tests; no claims about market profitability."""
import unittest,copy
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import numpy as np
from curve_lab.advanced import kalman_beta, covariance,dual_hedge
from curve_lab.execution import ladder,fill_price,roundtrip_cross,book_flow,adverse_flow
from curve_lab.feed import cash_quotes,assemble
from curve_lab.carry import basket_metrics,cash_basis
from curve_lab.engine import Config,Lab,SPECS,cost,pnl
from curve_lab.keyrisk import cash_krd,vectors,portfolio
from curve_lab.walkforward import select,walkforward
from test_curve_lab import Q
from test_curve_hedge import quote_fixture
from test_basis_engine import BASE,MASTER_DATA

def row(bundle):
    return {"timestamp_utc":bundle["timestamp"],"3y_contract":bundle["contract"],"3y_book_firm":"True",
            "3y_book_time":bundle["timestamp"],"3y_best_bid":104.37,"3y_best_ask":104.38,
            "3y_bid1_qty":100,"3y_ask1_qty":100}

class V2Tests(unittest.TestCase):
    def test_depth_vwap_and_cost(self):
        q=replace(Q("f3y",3,3,30000),bid=100,ask=100.01,bid_size=2,ask_size=2,
                  bids=((100,2),(99.99,4)),asks=((100.01,2),(100.02,4)))
        self.assertAlmostEqual(fill_price(q,4),100.015)
        self.assertAlmostEqual(fill_price(q,-4),99.995)
        self.assertIsNone(fill_price(q,4,.5))
        self.assertIsNone(fill_price(q,3,1,1))
        self.assertAlmostEqual(roundtrip_cross(q,4),80000,places=4)
        cfg=Config(futures_roundtrip_fee_krw=0,package_reserve_krw=0,extra_slippage_ticks_per_future_side=1.)
        c=cost(("f3y",),[4],{"f3y":q},cfg)
        self.assertAlmostEqual(c["total_krw"],160000,places=4)
        self.assertAlmostEqual(pnl({"f3y":q},{"f3y":q},("f3y",),[4],c["extra_krw"],cfg),-160000,places=4)
    def test_ladder_validation(self):
        r={}
        for i in range(1,6):
            r[f"3y_ask{i}_price"]=100+i*.01;r[f"3y_ask{i}_qty"]=i
        self.assertEqual(len(ladder(r,"3y","ask",100.01,1)),5)
        r["3y_ask3_price"]=99
        self.assertEqual(ladder(r,"3y","ask",100.01,1),())
    def test_kalman_and_covariance(self):
        rng=np.random.default_rng(31);x=rng.normal(0,.007,100)
        y=1.2*x+rng.normal(0,.001,100)
        hist=[dict(f3y=a,f10y=b) for a,b in zip(3+np.cumsum(x),3+np.cumsum(y))]
        self.assertAlmostEqual(kalman_beta(hist)["beta"],1.2,delta=.15)
        c=covariance(hist,("f3y","f10y"))
        self.assertTrue(np.all(np.linalg.eigvalsh(c)>=0))
        self.assertIsNone(kalman_beta(hist[:20]))
    def test_dual_integer_and_risk_limits(self):
        rng=np.random.default_rng(7);d=rng.normal(size=(100,2))*.005
        c=.7*d[:,0]+.3*d[:,1]+rng.normal(0,.0002,100)
        hist=[dict(f3y=a,f10y=b,**{"5y":z}) for a,b,z in zip(3+np.cumsum(d[:,0]),3.4+np.cumsum(d[:,1]),3.2+np.cumsum(c))]
        keys=("5y","f3y","f10y")
        q={"5y":Q("5y",3.2,5,50000),"f3y":Q("f3y",3,3,30000),"f10y":Q("f10y",3.4,10,80000)}
        r=dual_hedge(keys,q,hist,Config())
        self.assertEqual(r["quantities"][0],2)
        self.assertTrue(all(isinstance(x,int) for x in r["quantities"]))
        self.assertLess(abs(r["parallel_bpv"]),40001)
        self.assertLess(r["estimated_bar_pnl_sd_krw"],r["unhedged_bar_pnl_sd_krw"])
    def test_rp_and_curve_decomposition(self):
        x=quote_fixture();q=assemble(row(x),BASE,{x["contract"]:x},MASTER_DATA,Path("."),1e8,False)
        f=q["f3y"];self.assertEqual(f.basis["status"],"available")
        r=cash_basis(q["5y"],f,BASE);self.assertEqual(r["status"],"available")
        self.assertAlmostEqual(r["raw_spot_gap_bp"]+r["carry_shift_bp"],r["curve_mismatch_bp"]+r["basket_residual_bp"])
        x2=copy.deepcopy(x)
        for y in x2["bonds"].values():y["repo_pct"]+=1
        b=basket_metrics(x2,row(x2),MASTER_DATA,Path("."),BASE)
        self.assertGreater(b["fair"],f.basis["fair"])
        x2["bonds"]["26-5"]["funding_through"]="2026-12-25"
        self.assertEqual(basket_metrics(x2,row(x2),MASTER_DATA,Path("."),BASE)["status"],"unavailable")
    def test_krd_zero_coupon_and_basket(self):
        r=cash_krd([(5.,100.)],100*np.exp(-.03*5),1e8,[2.,5.,10.],np.exp(-.03*np.array([2.,5.,10.])))
        self.assertAlmostEqual(r[1],np.sinh(.0005)*100*np.exp(-.15)*1e6,places=5)
        self.assertAlmostEqual(r[0],0)
        x=quote_fixture();q=assemble(row(x),BASE,{x["contract"]:x},MASTER_DATA,Path("."),1e8,False)
        l=Lab(Config());r=l.update(dict(bucket=1,timestamp=BASE,available_at=BASE+timedelta(seconds=1),quotes=q))
        self.assertEqual(r["key_rate_vectors"]["f3y"]["method"],"actual_basket_model_delta_zero_curve")
        p=portfolio(("3y","f3y"),[1,-1],r["key_rate_vectors"],r["curve"]["maturities"])
        self.assertAlmostEqual(sum(p["signed_krd_krw_per_bp"]),p["net_krd_krw_per_bp"])
    def test_walkforward_selection(self):
        s=lambda net,unresolved=0:dict(closed=5,net_closed_krw=net,max_closed_drawdown_krw=10,unresolved=unresolved,open_at_end=0)
        self.assertEqual(select([[{"x":s(100)},{"x":s(40)}]],"x",5),0)
        self.assertEqual(select([[{"x":s(100,1)},{"x":s(40)}]],"x",5),1)
        self.assertIsNone(select([[{"x":s(-100)},{"x":s(40)}]],"x",10))
        b=[dict(bucket=i,timestamp=BASE+timedelta(days=i),available_at=BASE+timedelta(days=i,seconds=1),quotes={}) for i in range(3)]
        r=walkforward(b,Config(),train_days=1,min_trades=1)
        self.assertEqual(r["daily"][0]["train_days_available"],0)
        self.assertTrue(all(x["base"]["selected_days"]==0 for x in r["aggregate"].values()))
    def test_optional_flow_guard(self):
        q=replace(Q("f3y",3,3,30000),bid_size=1,ask_size=9,bids=tuple((100-i*.01,1) for i in range(5)),asks=tuple((100.01+i*.01,9) for i in range(5)))
        self.assertAlmostEqual(book_flow(q)["weighted_imbalance"],-.8)
        self.assertTrue(adverse_flow(("f3y",),[1],{"f3y":q},.5))
        self.assertFalse(adverse_flow(("f3y",),[-1],{"f3y":q},.5))
        self.assertFalse(adverse_flow(("f3y",),[1],{"f3y":q},None))
    def test_config_bounds(self):
        for kw in ({"depth_fraction":0},{"dual_contract_cap":101},{"cash_exit_kst":"08:00"}):
            with self.assertRaises(ValueError):Config(**kw)

if __name__=="__main__":unittest.main()
