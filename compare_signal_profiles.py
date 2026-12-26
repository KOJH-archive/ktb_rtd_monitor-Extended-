"""Fixed legacy vs stable replay comparison on identical RTD CSV inputs.
No parameter selection by reported P&L; reports marks separately.
"""
from __future__ import annotations
import argparse,json
from dataclasses import replace
from statistics import median
from pathlib import Path
from app_settings import load_settings
from paper_backtest import replay

def summarize(trades, stats):
    closed=[r for r in trades if r["status"]=="closed"]
    pnl=[float(r["net_pnl_points"]) for r in closed]
    equity=peak=drawdown=0.
    for x in pnl:
        equity+=x;peak=max(peak,equity);drawdown=max(drawdown,peak-equity)
    return dict(**stats,closed_net_points=sum(pnl),
                median_holding_minutes=median(float(x["holding_minutes"]) for x in closed) if closed else None,
                win_ratio=sum(x>0 for x in pnl)/len(pnl) if pnl else None,
                closed_max_drawdown_points=drawdown,
                unclosed_mark_points=sum(float(r["mark_net_pnl_points"]) for r in trades if r["status"]!="closed"))

def compare(paths,settings_path,cost_points=None):
    settings=load_settings(settings_path)
    if cost_points is not None:
        if not 0<=cost_points<100:raise ValueError("invalid additional cost")
        settings=replace(settings,execution=replace(settings.execution,extra_roundtrip_cost_points=cost_points))
    out={"additional_roundtrip_cost_points":settings.execution.extra_roundtrip_cost_points,
         "notes":["Identical inputs and costs, separate daily runs; no forced close across gaps",
                  "Fractional beta, next quote paper fills only; unresolved marks excluded from closed P&L",
                  "Zero additional costs do not represent known broker fees",
                  "Fixed settings, not tuned or validated alpha"],"files":[]}
    for p in paths:
        day={"file":p.name}
        for label,enabled in (("legacy",False),("stable",True)):
            cfg=replace(settings,stability=replace(settings.stability,enabled=enabled))
            stats={};trades=replay(p,settings_path,stats,settings_override=cfg)
            day[label]=summarize(trades,stats)
        out["files"].append(day)
    for label in ("legacy","stable"):
        out[label+"_total"]={k:sum(f[label][k] for f in out["files"]) for k in
                               ("rows","ready_rows","state_transitions","entry_intents","canceled_entries","entries","closed","unclosed","direct_reversals","closed_net_points")}
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("csv",nargs="+",type=Path)
    p.add_argument("--settings",type=Path,default=Path("settings.json"))
    p.add_argument("--cost-points",type=float)
    p.add_argument("--output",type=Path)
    a=p.parse_args()
    report=compare(a.csv,a.settings,a.cost_points)
    if a.output:
        a.output.parent.mkdir(parents=True,exist_ok=True)
        with a.output.open("x",encoding="utf-8") as f:json.dump(report,f,ensure_ascii=False,indent=2,allow_nan=False)
    print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
if __name__=="__main__":main()
