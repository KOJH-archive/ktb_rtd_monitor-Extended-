import unittest,tempfile,csv,json
from pathlib import Path
from datetime import datetime,timedelta,timezone,date
import numpy as np
from basis_engine import load_master,dirty_from_yield,standard_price
from curve_lab.feed import Quote,bars,cash_quotes,futures_quotes
from curve_lab.models import bootstrap,cashflows,butterfly_weights,pca,ar1
from curve_lab.engine import Config,Strategy,Lab,quantities,risk,cost,pnl,SPECS
from curve_lab.live import Tail,LiveFeed
from test_curve_hedge import quote_fixture
from test_basis_engine import BASE,MASTER_DATA

class CurveLabTests(unittest.TestCase):
    def test_discount_reprices(self):
        settle=date(2026,12,28)
        bonds=[MASTER_DATA["bonds"][x] for x in ("26-7","26-12","26-9","26-13")]
        rows=[(b,settle,dirty_from_yield(b,settle,3.4+.1*i)) for i,b in enumerate(bonds)]
        c=bootstrap(rows)
        for b,_,p in rows:
            v=sum(a*np.exp(np.interp(t,[0]+c["maturities"],[0]+list(np.log(c["discount_factors"])))) for t,a in cashflows(b,settle))
            self.assertAlmostEqual(v,p,places=8)
    def test_weights_pca(self):
        w=butterfly_weights(2,3,5)
        self.assertAlmostEqual(sum(w),0);self.assertAlmostEqual(np.dot(w,[2,3,5]),0)
        rng=np.random.default_rng(21)
        y=np.cumsum(rng.normal(size=(100,4)),axis=0)
        self.assertAlmostEqual(sum(pca(y)["explained"]),1)
    def test_ar1(self):
        rng=np.random.default_rng(32);x=[0.]
        for i in range(300):x.append(.85*x[-1]+rng.normal())
        self.assertIsNotNone(ar1(x));self.assertIsNone(ar1([1]*30))
    def test_real_schema(self):
        bundle=quote_fixture(); q=cash_quotes(bundle,BASE,MASTER_DATA,Path("."),1e8)
        self.assertEqual(set(q),{"2y","3y","5y","10y"})
        row={"3y_contract":bundle["contract"],"3y_book_firm":"True","3y_book_time":BASE.isoformat(),
             "3y_best_bid":104.37,"3y_best_ask":104.38,"3y_bid1_qty":100,"3y_ask1_qty":100}
        self.assertIn("f3y",futures_quotes(row,BASE,MASTER_DATA))
        row["3y_book_time"]=(BASE-timedelta(seconds=4)).isoformat()
        self.assertEqual(futures_quotes(row,BASE,MASTER_DATA),{})
    def test_sizing_cost_and_pnl(self):
        q={"f3y":Q("f3y",3,3,30000),"f10y":Q("f10y",3.5,10,80000)}
        qty=quantities("3F10F_DV01",q,[],Config())
        self.assertEqual(qty,[-8,3]);self.assertEqual(risk(tuple(q),qty,q)["parallel_bpv"],0)
        self.assertIsNone(cost(tuple(q),qty,q,Config()))
        c=cost(tuple(q),qty,q,Config(futures_roundtrip_fee_krw=1000,package_reserve_krw=2000))
        self.assertAlmostEqual(c["total_krw"],123000,places=5)
        self.assertAlmostEqual(pnl(q,q,tuple(q),qty,c["extra_krw"]),-c["total_krw"])
    def test_past_only_signal_gap(self):
        cfg=Config(training_bars=30,confirm_bars=1,entry_z=1.8,futures_roundtrip_fee_krw=0,package_reserve_krw=0)
        s=Strategy("3F10F_DV01",cfg)
        rng=np.random.default_rng(1);x=0.
        t=datetime(2026,12,28,0,tzinfo=timezone.utc)
        def bar(i,v):
            a=t+timedelta(seconds=30*i+29)
            return dict(bucket=i,timestamp=a,available_at=a+timedelta(seconds=1),
                        quotes={"f3y":Q("f3y",3,3,30000),"f10y":Q("f10y",3.5+v,10,80000)})
        for i in range(30):
            x=.85*x+rng.normal(0,.01);s.update(bar(i,x))
        s.update(bar(30,.3))
        self.assertEqual(s.latest["status"],"candidate_next_bar")
        self.assertIsNone(s.position)
        s.update(bar(31,.3));self.assertIsNotNone(s.position)
        s.update(bar(33,.3));self.assertTrue(s.blocked);self.assertEqual(s.trades[0]["status"],"unresolved")
    def test_unverified_no_signal(self):
        q=Q("f3y",3,3,30000)
        q=Quote(**{**q.__dict__,"verified":False})
        s=Strategy("3F10F_DV01",Config())
        s.update(dict(bucket=1,timestamp=BASE,available_at=BASE+timedelta(seconds=1),quotes={"f3y":q,"f10y":Q("f10y",3.5,10,80000)}))
        self.assertEqual(s.latest["status"],"unverified_quote")
    def test_tail_partial(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"x";p.write_bytes(b"a\nb")
            t=Tail(p);self.assertEqual(list(t.lines()),["a"])
            with p.open("ab") as f:f.write(b"c\n")
            self.assertEqual(list(t.lines()),["bc"])
    def test_cash_point_in_time(self):
        bundle=quote_fixture();start=BASE.replace(second=0,microsecond=0)
        row=lambda t:{"timestamp_utc":t.isoformat(),"3y_contract":bundle["contract"],"3y_book_firm":"true","3y_book_time":t.isoformat(),"3y_best_bid":104.37,"3y_best_ask":104.38,"3y_bid1_qty":100,"3y_ask1_qty":100}
        ts=start+timedelta(seconds=29)
        bundle["timestamp"]=(ts+timedelta(seconds=1)).isoformat()
        result=list(bars([row(ts),row(ts+timedelta(seconds=1))],[bundle],MASTER_DATA,Path("."),30,1e8))
        self.assertEqual(set(result[0]["quotes"]),{"f3y"})

def Q(key,y,m,bpv):
    return Quote(key,key,y,m,bpv,100,100.01,1e6,1000,1000,1000,"2026-12-28","future")
if __name__=="__main__":unittest.main()
