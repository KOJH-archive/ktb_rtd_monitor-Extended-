"""Exact workbook layout, not real-time RTD connectivity tests."""
import unittest,tempfile,csv
from datetime import datetime,timezone
from pathlib import Path
from curve_lab.master_rtd import parse_master,validate_layout,formula,EXTRA,ALIASES,MasterLog
from curve_lab.feed import master_observation,bars
from curve_lab.engine import Lab,Config
from basis_engine import load_master

def fixture():
    b=[[None]*14 for _ in range(11)]
    for tenor,o in (("3y",0),("10y",8)):
        price=100 if tenor=="3y" else 110
        b[0][o+5]=price
        for j in range(5):
            b[j][o:o+3]=[j+1,j+10,price+(5-j)*.01]
            b[j+5][o+2:o+5]=[price-j*.01,j+20,j+2]
        b[10][o:o+5]=[15,60,None,110,20]
    return b,[[3.0],[3.5],[100],[90],[100],[3.1],[200],[180],[110],[3.6],[3.2]]

class MasterTests(unittest.TestCase):
    def test_exact_level_mapping(self):
        b,e=fixture();r=parse_master(b,e,datetime.now(timezone.utc))
        self.assertEqual(r["3y_ask1_qty"],14)
        self.assertEqual(r["3y_ask5_qty"],10)
        self.assertEqual(r["10y_bid1_count"],2)
        self.assertEqual(r["3y_foreign_net"],10)
        self.assertAlmostEqual(r["cash_3s5s_bp"],20)
        self.assertEqual(r["3y_contract"],"")
        self.assertEqual(r["3y_book_firm"],"")
    def test_layout(self):
        b=[[None]*14 for _ in range(11)]
        for tenor,o in (("3y",0),("10y",8)):
            alias=ALIASES[tenor]
            for j in range(5):
                for k,f in ((0,14595-4*j),(1,14515-j),(2,14505-j)):b[j][o+k]=formula(f,alias)
                for k,f in ((2,14531+j),(3,14541+j),(4,14581+4*j)):b[j+5][o+k]=formula(f,alias)
            for k,f in ((0,14625),(1,14621),(3,14623),(4,14627)):b[10][o+k]=formula(f,alias)
            b[0][o+5]=formula(15001,alias)
        e=[[formula(f,s)] for _,f,s in EXTRA]
        validate_layout(b,e);e[-1][0]="=1"
        with self.assertRaises(ValueError):validate_layout(b,e)
    def test_missing_no_fabrication(self):
        b,e=fixture();e[-1][0]="#N/A";b[0][2]=None
        r=parse_master(b,e,datetime.now(timezone.utc))
        self.assertIsNone(r["cash_3s5s10s_belly_bp"])
        self.assertFalse(r["3y_book_valid"])
        self.assertIsNone(r["3y_standard_bpv_krw"])
    def test_master_replay_observes_without_trading(self):
        from datetime import timedelta
        b,e=fixture();now=datetime(2026,12,28,0,0,29,tzinfo=timezone.utc)
        r=parse_master(b,e,now);r2=parse_master(b,e,now+timedelta(seconds=1))
        bar=list(bars([r,r2],[],load_master(),Path("."),30,1e8))[0]
        self.assertEqual(bar["quotes"],{})
        data=Lab(Config()).update(bar)
        self.assertAlmostEqual(data["master_observation"]["cash_spread_bp"],50.)
        self.assertTrue(all(x["status"]=="data_unavailable" for x in data["strategies"]))
    def test_daily_log(self):
        b,e=fixture();r=parse_master(b,e,datetime(2026,12,28,0,tzinfo=timezone.utc))
        with tempfile.TemporaryDirectory() as d:
            log=MasterLog(d);p=log.append(r);log.append(r)
            self.assertEqual(p.name,"master_rtd_20261228.csv")
            with p.open(encoding="utf-8") as f:self.assertEqual(len(list(csv.DictReader(f))),2)
if __name__=="__main__":unittest.main()
