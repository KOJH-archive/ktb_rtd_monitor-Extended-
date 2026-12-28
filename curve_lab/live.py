"""Incremental reader of existing append-only RTD logs; no collector changes."""
from __future__ import annotations
import csv,json
from collections import deque
from pathlib import Path
from basis_engine import dt
from curve_lab.feed import assemble,master_observation

class Tail:
    def __init__(self,path):
        self.path=Path(path);self.offset=0;self.identity=None
    def lines(self):
        with self.path.open("rb") as f:
            import os
            stat=os.fstat(f.fileno());iden=(stat.st_dev,stat.st_ino)
            if self.identity is not None and (iden!=self.identity or stat.st_size<self.offset):
                raise ValueError("log rotated/truncated; restart with new file")
            self.identity=iden;f.seek(self.offset)
            while True:
                raw=f.readline()
                if not raw or not raw.endswith(b"\n"):break
                self.offset=f.tell()
                yield raw.decode("utf-8-sig" if self.offset==len(raw) else "utf-8").rstrip("\r\n")

class LiveFeed:
    def __init__(self,futures,cash,master,archive,cfg):
        self.f=Tail(futures);self.c=Tail(cash) if cash else None
        self.master=master;self.archive=Path(archive);self.cfg=cfg
        self.pending=deque();self.latest={};self.pc=None;self.pf=None
        self.header=None;self.old=None;self.bucket=None;self.watermark=None
    def poll(self):
        if self.c:
            for line in self.c.lines():
                if not line.strip():continue
                x=json.loads(line);t=dt(x["timestamp"])
                if self.pc and t<self.pc:raise ValueError("nonmonotonic cash log")
                self.pc=t
                # Late-arriving historical bundles never revise a previously emitted bar.
                self.pending.append(x)
        for line in self.f.lines():
            row=next(csv.reader([line]))
            if self.header is None:
                self.header=row
                if "timestamp_utc" not in row:raise ValueError("wrong futures header")
                continue
            if len(row)!=len(self.header):raise ValueError("bad CSV line")
            row=dict(zip(self.header,row));t=dt(row["timestamp_utc"])
            if self.pf and t<=self.pf:raise ValueError("nonmonotonic futures log")
            self.pf=t;idx=int(t.timestamp())//self.cfg.bar_seconds
            if self.bucket is not None and idx!=self.bucket:
                s=dt(self.old["timestamp_utc"]);quotes={}
                while self.pending and dt(self.pending[0]["timestamp"])<=s:
                    x=self.pending.popleft();self.latest[x["contract"]]=x
                if idx==self.bucket+1 and 0<=(self.bucket+1)*self.cfg.bar_seconds-s.timestamp()<=3:
                    quotes=assemble(self.old,s,self.latest,self.master,self.archive,self.cfg.cash_lot_krw,False)
                self.watermark=s
                yield dict(bucket=self.bucket,timestamp=s,available_at=t,quotes=quotes,master_observation=master_observation(self.old) if idx==self.bucket+1 and 0<=(self.bucket+1)*self.cfg.bar_seconds-s.timestamp()<=3 else None)
            self.old=row;self.bucket=idx
