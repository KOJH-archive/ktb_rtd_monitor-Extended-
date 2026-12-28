"""Offline, chronological component replay. No trading connectivity."""
from __future__ import annotations
import argparse,json
from pathlib import Path
from basis_engine import load_master
from curve_lab.engine import Config,Lab
from curve_lab.feed import bars,json_rows,csv_rows

def config(path):
    return Config(**json.loads(Path(path).read_text(encoding="utf-8-sig"))) if path else Config()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--futures",required=True);p.add_argument("--cash")
    p.add_argument("--master",default="basis_baskets.json");p.add_argument("--archive",default="data/benchmark_versions")
    p.add_argument("--config");p.add_argument("--output",default="curve_lab_report.json")
    p.add_argument("--allow-unverified-futures",action="store_true",help="Show indicative quotes only; no paper entries")
    a=p.parse_args();cfg=config(a.config);lab=Lab(cfg)
    for bar in bars(csv_rows(a.futures),json_rows(a.cash),load_master(a.master),Path(a.archive),cfg.bar_seconds,cfg.cash_lot_krw,a.allow_unverified_futures):lab.update(bar)
    report=lab.report()
    Path(a.output).write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
    print(json.dumps({k:v["summary"] for k,v in report["strategies"].items()},indent=2,ensure_ascii=False))
if __name__=="__main__":main()
