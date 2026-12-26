import copy,tempfile,unittest
from datetime import datetime,timedelta,timezone,date
from pathlib import Path
from benchmark_roll import FIELDS,RollMonitor,live_master,resolve_code,isin_valid
from basis_engine import load_master
from basis_rtd_collector import combine_benchmark_rows,normalize_hedges,FIELDS as BASIS_FIELDS
from single_bond_hedge import evaluate_single_bonds

BASE=load_master()
T=datetime(2026,12,24,1,tzinfo=timezone.utc)
ISSUES={"2y":("26-7","2026-09-10"),"3y":("26-12","2026-12-10"),"5y":("26-9","2026-09-10"),"10y":("26-13","2026-12-10")}
def table(at=T,next_roll=False):
    out=[list(FIELDS)]
    for tenor,(code,issue) in ISSUES.items():
        b=BASE["bonds"][code]
        if next_roll and tenor=="2y":
            # Synthetic instrument for roll test only; not a real listing.
            isin=next("KR123456789"+str(i) for i in range(10) if isin_valid("KR123456789"+str(i)))
            code,issue,b="27-1","2027-03-10",dict(isin=isin,name="국고03500-2903",coupon_pct=3.5,maturity="2029-03-10")
        r=dict(tenor=tenor,bond_code=code,isin=b["isin"],name=b["name"],coupon_pct=b["coupon_pct"],
               issue_date=issue,maturity=b["maturity"],effective_date=issue,source="SYNTHETIC_TEST",
               reference_timestamp=at.isoformat(),quote_isin=b["isin"],timestamp=at.isoformat(),
               spot_settlement=at.date().isoformat(),quote_kind="yield_pct",bid=3.51,ask=3.5,firm=True)
        out.append([r.get(k) for k in FIELDS])
    return out

class RollTests(unittest.TestCase):
    def setUp(self):
        self.d=tempfile.TemporaryDirectory();self.addCleanup(self.d.cleanup)
        self.path=Path(self.d.name)/"benchmark_status.json"
        self.m=RollMonitor(self.path,BASE)
    def activate(self,at=T,next_roll=False):
        self.m.observe(table(at,next_roll),at)
        t=at+timedelta(seconds=1)
        return self.m.observe(table(t,next_roll),t),t
    def test_activation_and_live_gate(self):
        (m,q,r),t=self.activate()
        self.assertEqual(resolve_code(m,"3y",t.date()),"26-12")
        self.assertEqual(live_master(t,self.path,BASE,now=t)["benchmark_mode"],"auto_active")
        self.assertEqual(live_master(t-timedelta(seconds=1),self.path,BASE,now=t)["benchmark_mode"],"auto_blocked")
        self.assertEqual(live_master(t,self.path,BASE,now=t+timedelta(seconds=7))["benchmark_mode"],"auto_blocked")
    def test_roll_and_archive(self):
        (_,_,_),t=self.activate()
        nxt=datetime(2027,3,10,1,tzinfo=timezone.utc)
        m,_,_=self.m.observe(table(nxt,True),nxt)
        self.assertEqual(m["benchmark_mode"],"auto_blocked")
        (m,_,_),t=self.activate(nxt+timedelta(seconds=1),True)
        self.assertEqual(resolve_code(m,"2y",t.date()),"27-1")
        self.assertEqual(len(list((self.path.parent/"benchmark_versions").glob("*.json"))),2)
        self.assertEqual(self.m.observe(table(t+timedelta(seconds=1)),t+timedelta(seconds=1))[0]["benchmark_mode"],"auto_blocked")
    def test_wrong_identity_and_stale_metadata(self):
        self.activate()
        t=T+timedelta(seconds=3); bad=table(t);bad[1][FIELDS.index("quote_isin")]="KR0000000000"
        self.assertEqual(self.m.observe(bad,t)[0]["benchmark_mode"],"auto_blocked")
        self.assertEqual(self.m.observe(table(T),T+timedelta(minutes=6))[0]["benchmark_mode"],"auto_blocked")
    def test_quote_generation_and_roll_version(self):
        (m,q,refs),t=self.activate()
        raw=combine_benchmark_rows([list(BASIS_FIELDS)],m,q,refs,t)
        bundles=normalize_hedges(raw,m,t)
        self.assertGreaterEqual(len(bundles),2)
        b=next(x for x in bundles if x["contract"]=="KTB3F2703")
        b["future"]=dict(timestamp=t.isoformat(),bid=104.37,ask=104.38,bid_qty=100,ask_qty=100,firm=True)
        with self.assertRaises(ValueError):evaluate_single_bonds(b,m)
        b["benchmark_version"]=m["benchmark_version"]
        self.assertEqual(next(x for x in evaluate_single_bonds(b,m)["rows"] if x["code"]=="26-12")["status"],"ok")
        old=copy.deepcopy(q);old["3y"]["timestamp"]=(t-timedelta(seconds=1)).isoformat()
        raw=combine_benchmark_rows([list(BASIS_FIELDS)],m,old,refs,t)
        self.assertFalse(any(row[1]=="26-12" for row in raw[1:]))
    def test_restart_requires_reconfirmation(self):
        self.activate()
        m=RollMonitor(self.path,BASE);t=T+timedelta(seconds=4)
        self.assertEqual(m.observe(table(t),t)[0]["benchmark_mode"],"auto_blocked")
        self.assertEqual(m.observe(table(t+timedelta(seconds=1)),t+timedelta(seconds=1))[0]["benchmark_mode"],"auto_active")
if __name__=="__main__":unittest.main()
