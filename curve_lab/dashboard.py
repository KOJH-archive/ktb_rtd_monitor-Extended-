"""Independent read-only desktop dashboard. Run from project root."""
from __future__ import annotations
import argparse,json,threading,queue,time
from pathlib import Path
from datetime import datetime,timezone
from basis_engine import load_master,dt
from curve_lab.cli import config
from curve_lab.engine import Lab
from curve_lab.live import LiveFeed

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--futures");p.add_argument("--cash");p.add_argument("--master",default="basis_baskets.json")
    p.add_argument("--archive",default="data/benchmark_versions");p.add_argument("--config")
    a=p.parse_args()
    import tkinter as tk
    from tkinter import ttk,filedialog
    root=tk.Tk();root.title("KTB Curve Lab | 독립 연구 / PAPER");root.geometry("1200x780")
    style=ttk.Style();style.theme_use("clam")
    style.configure("Treeview",rowheight=29,font=("맑은 고딕",10))
    header=ttk.Frame(root,padding=12);header.pack(fill="x")
    ttk.Label(header,text="국채 커브 상대가치",font=("맑은 고딕",20,"bold")).pack(anchor="w")
    status=tk.StringVar(value="파일 선택 후 시작 · 실주문 없음")
    ttk.Label(header,textvariable=status).pack(anchor="w")
    opts=ttk.Frame(root,padding=8);opts.pack(fill="x")
    paths={k:tk.StringVar(value=getattr(a,k) or "") for k in ("futures","cash","config","master","archive")}
    for i,(k,label) in enumerate(zip(paths,("선물 CSV","현물 JSONL (선택)","설정 JSON (선택)","종목 마스터","벤치마크 이력"))):
        ttk.Label(opts,text=label).grid(row=i,column=0,sticky="w")
        ttk.Entry(opts,textvariable=paths[k],width=93).grid(row=i,column=1,sticky="ew")
        def choose(key=k):
            path=filedialog.askdirectory() if key=="archive" else filedialog.askopenfilename()
            if path:paths[key].set(path)
        ttk.Button(opts,text="찾기",command=choose).grid(row=i,column=2)
    opts.columnconfigure(1,weight=1)
    cols=("strategy","status","z","half","qty","parallel","cost","net","pnl")
    table=ttk.Treeview(root,columns=cols,show="headings",height=8)
    for c,l,w in zip(cols,("전략","상태","Z","반감기(분)","수량 (+매수)","잔여 BPV","총비용(원)","목표거리-비용","청산손익"),(147,148,65,90,135,105,115,120,110)):
        table.heading(c,text=l);table.column(c,width=w,anchor="center")
    table.pack(fill="x",padx=10,pady=8)
    detail=tk.Text(root,height=13,font=("Consolas",10),wrap="word");detail.pack(fill="both",expand=True,padx=10,pady=5)
    messages=queue.Queue(maxsize=1);stop=threading.Event();state={"started":False,"latest":None}
    def post(value):
        try:messages.get_nowait()
        except queue.Empty:pass
        try:messages.put_nowait(value)
        except queue.Full:pass
    def worker(options):
        try:
            cfg=config(options["config"]);lab=Lab(cfg)
            reader=LiveFeed(options["futures"],options["cash"],load_master(options["master"]),options["archive"],cfg)
            while not stop.is_set():
                changed=False
                for b in reader.poll():lab.update(b);changed=True
                if changed:post(("ok",lab.latest,{k:s.summary() for k,s in lab.strategies.items()}))
                stop.wait(1)
        except Exception as exc:post(("error",str(exc),{}))
    def start():
        if state["started"]:return
        options={k:v.get().strip() for k,v in paths.items()}
        if not options["futures"]:status.set("선물 CSV를 선택하세요.");return
        state["started"]=True;button.configure(state="disabled");status.set("기존 로그 읽는 중…")
        threading.Thread(target=worker,args=(options,),daemon=True).start()
    button=ttk.Button(opts,text="읽기 시작",command=start);button.grid(row=5,column=1,sticky="e")
    def f(v):return "—" if v is None else (f"{v:,.1f}" if isinstance(v,(float,int)) else str(v))
    def tick():
        try:
            kind,data,sums=messages.get_nowait()
            if kind=="error":status.set("중단: "+data);state["latest"]=None
            else:
                state["latest"]=data
                for item in table.get_children():table.delete(item)
                for s in data["strategies"]:
                    name=s["strategy"];r=s.get("stats") or {};c=s.get("cost") or {}
                    table.insert("", "end",values=(name,s["status"],f(s.get("z")),f(s.get("half_life_minutes")),s.get("quantities","—"),
                           f(r.get("parallel_bpv")),f(c.get("total_krw")),f(s.get("net_target_distance_krw")),f(sums[name]["net_closed_krw"])))
                detail.delete("1.0","end");detail.insert("end",json.dumps(data,ensure_ascii=False,indent=2))
        except queue.Empty:pass
        if state["latest"]:
            data=state["latest"];seconds=(datetime.now(timezone.utc)-dt(data["available_at"])).total_seconds()
            status.set(("과거/지연 로그 · " if seconds>65 else "RTD 로그 관찰 · ")+data["timestamp"]+" | PAPER ONLY")
        root.after(500,tick)
    def close():stop.set();root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.after(500,tick);root.mainloop()
if __name__=="__main__":main()
