import unittest,tempfile,csv
from dataclasses import replace
from pathlib import Path
from app_settings import AppSettings,RVSettings,StabilitySettings,ExecutionSettings
from stable_signal import StableRV,book_quality
from signal_engine import SignalEngine,SignalResult
from test_safety import quote
from paper_backtest import replay
from unittest.mock import patch
from datetime import timedelta
from test_safety import START
from extra_settings import AlertRule
from market_extensions import AlertEngine

CFG=StabilitySettings(enabled=True,decision_seconds=5,smooth_seconds=10,fast_reference_seconds=60,
                      entry_confirm_seconds=10,exit_confirm_seconds=5,min_hold_seconds=15,
                      max_hold_seconds=120,cooldown_seconds=20,entry_valid_seconds=5,fast_entry_z=.5,stop_sigma=1)
SET=AppSettings(rv=RVSettings(beta=1,entry_z=2,exit_z=1.0,core_minutes=2,fast_event_window=3),stability=CFG)
CORE=dict(ready=True,level_mean=0.,level_stdev=.1)
def row(t,v):return quote(t,100+v)

def warmed():
    s=StableRV(SET,1)
    for i in range(70):s.update(row(i,.02 if i//5%2 else -.02),CORE)
    return s

def activate(s):
    for i in range(70,100):
        r=s.update(row(i,.35),CORE)
        if r["transition"]=="entry":return i,r
    raise AssertionError("not activated")
class StabilityTests(unittest.TestCase):
    def test_confirm_fixed_clock_and_frozen_levels(self):
        s=warmed();t,r=activate(s)
        self.assertEqual(t%5,0)
        self.assertEqual(r["state"],1);self.assertTrue(r["entry_allowed"])
        self.assertAlmostEqual(r["target"],.1)
        stop=r["stop"]
        for i in range(t+1,t+10):
            r=s.update(row(i,.28),dict(CORE,level_mean=.9))
        self.assertEqual(r["state"],1);self.assertEqual(r["stop"],stop);self.assertAlmostEqual(r["target"],.1)
        self.assertFalse(r["entry_allowed"])
    def test_stop_bypasses_min_hold_and_cooldown_no_reverse(self):
        s=warmed();t,r=activate(s)
        r=s.update(row(t+1,.6),CORE)
        self.assertEqual(r["state"],0);self.assertTrue(r["transition"].startswith("exit:"))
        for i in range(t+2,t+20):
            r=s.update(row(i,-.5),CORE)
            self.assertEqual(r["state"],0)
    def test_target_exit_not_immediate(self):
        s=warmed();t,r=activate(s)
        for i in range(t+1,t+15):
            r=s.update(row(i,.05),CORE)
            self.assertEqual(r["state"],1)
        for i in range(t+15,t+26):
            r=s.update(row(i,.05),CORE)
        self.assertEqual(r["state"],0);self.assertEqual(r["phase"],"cooldown")
    def test_cost_target_not_full_mean(self):
        cfg=replace(SET,execution=ExecutionSettings(min_edge_to_roundtrip_cost=1.25,extra_roundtrip_cost_points=.18))
        s=StableRV(cfg,1)
        for i in range(70):s.update(row(i,.02 if i//5%2 else -.02),CORE)
        # .30 to mean is > .25 required but .20 to fixed exit band is not.
        for i in range(70,110):r=s.update(row(i,.30),CORE)
        self.assertEqual(r["state"],0)
    def test_missing_bucket_and_source_quality(self):
        s=warmed();t,r=activate(s)
        r=s.update(row(t+11,.35),CORE)
        self.assertEqual(r["transition"],"bucket_gap");self.assertEqual(r["state"],0)
        engine=SignalEngine(SET)
        engine.update(row(1,0))
        a=row(2,0);a["3y_book_firm"]=False
        r=engine.update(a)
        self.assertEqual(r.reset_reason,"source_quality");self.assertFalse(r.entry_allowed)
    def test_contract_change_clears_reference(self):
        e=SignalEngine(SET)
        e.update(dict(row(1,0),**{"3y_contract":"old"}))
        r=e.update(dict(row(2,0),**{"3y_contract":"new"}))
        self.assertEqual(r.reset_reason,"contract_or_session_change")
    def test_next_quote_recheck_and_one_attempt_per_idea(self):
        def sig(state,allowed,idea="one"):
            return SignalResult(None,None,state,"",True,allowed,None,dict(idea_id=idea))
        signals=[sig(1,True),sig(1,False),sig(1,True),sig(1,True),sig(0,False)]
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"r.csv";rows=[row(i,.3) for i in range(len(signals))]
            with p.open("w",newline="") as f:
                w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
            stats={}
            with patch("paper_backtest.SignalEngine.update",side_effect=signals):
                trades=replay(p,Path(d)/"unused.json",stats,settings_override=SET)
            self.assertEqual(trades,[]);self.assertEqual(stats["entry_intents"],1);self.assertEqual(stats["canceled_entries"],1)
    def test_alert_confirmation_does_not_survive_gap(self):
        a=AlertEngine((AlertRule("r","futures_spread","above",1,confirmation_seconds=10,cooldown_seconds=120),))
        self.assertEqual(a.update({"futures_spread":2},START,True),[])
        self.assertEqual(a.update({"futures_spread":2},START+timedelta(seconds=20),True),[])
        self.assertEqual(len(a.update({"futures_spread":2},START+timedelta(seconds=30),True)),1)
    def test_configuration_validation(self):
        with self.assertRaises(ValueError):replace(CFG,smooth_seconds=11)
        with self.assertRaises(ValueError):replace(CFG,entry_valid_seconds=99)
        with self.assertRaises(ValueError):replace(CFG,decision_seconds=True)
if __name__=="__main__":unittest.main()
