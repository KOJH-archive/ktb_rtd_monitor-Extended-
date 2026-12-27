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
    root=tk.Tk();root.title("KTB Curve Lab | 독립 연구 / PAPER");root.geometry("1360x920")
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
    cols=("strategy","status","z","half","qty","parallel","krd","cost","net","pnl")
    table=ttk.Treeview(root,columns=cols,show="headings",height=12)
    for c,l,w in zip(cols,("전략","상태","Z","반감기(분)","수량 (+매수)","잔여 BPV","KRD 위험(5bp)","총비용(원)","목표거리-비용","청산손익"),(133,175,55,80,125,95,125,105,120,110)):
        table.heading(c,text=l);table.column(c,width=w,anchor="center")
    table.pack(fill="x",padx=10,pady=8)
    tabs=ttk.Notebook(root);tabs.pack(fill="both",expand=True,padx=10,pady=5)
    risk_tab=ttk.Frame(tabs);carry_tab=ttk.Frame(tabs);detail_tab=ttk.Frame(tabs)
    tabs.add(risk_tab,text="금리곡선 / KRD");tabs.add(carry_tab,text="RP / 현선물 괴리");tabs.add(detail_tab,text="선택 전략 상세")
    canvas=tk.Canvas(risk_tab,height=210,bg="#fbfcfd",highlightthickness=0);canvas.pack(fill="both",expand=True)
    detail=tk.Text(detail_tab,height=12,font=("Consolas",10),wrap="word");detail.pack(fill="both",expand=True)
    master_tab=ttk.Frame(tabs);tabs.add(master_tab,text="Excel 마스터 관찰")
    master_text=tk.Text(master_tab,height=12,font=("맑은 고딕",10),wrap="word");master_text.pack(fill="both",expand=True)
    carry_text=tk.Text(carry_tab,height=12,font=("맑은 고딕",10),wrap="word");carry_text.pack(fill="both",expand=True)
    def redraw(*_):
        data=state.get("latest")
        if not data:return
        selection=table.selection()
        chosen=next((s for s in data["strategies"] if selection and s["strategy"]==selection[0]),None)
        detail.delete("1.0","end");detail.insert("end",json.dumps(chosen or {"message":"상단 전략을 선택하세요"},ensure_ascii=False,indent=2))
        canvas.delete("all");width=max(canvas.winfo_width(),500);height=max(canvas.winfo_height(),210)
        curve=data.get("curve")
        if not curve:
            canvas.create_text(20,30,anchor="w",text="현재 유효한 4개 지표물 금리곡선 없음",fill="#475569");return
        t=curve["maturities"];y=curve["zero_pct"]
        lo=min(y)-.02;hi=max(y)+.02;x0=55;x1=width*.48;y0=25;y1=height-35
        canvas.create_text(x0,12,anchor="w",text="제로금리 (%) · 실제 잔존만기",fill="#0f172a")
        coords=[]
        for a,b in zip(t,y):
            x=x0+(x1-x0)*a/max(t);yy=y1-(y1-y0)*(b-lo)/(hi-lo);coords.extend((x,yy))
            canvas.create_oval(x-3,yy-3,x+3,yy+3,fill="#2563eb",outline="")
            canvas.create_text(x,yy-12,text=f"{b:.3f}",fill="#1e3a8a");canvas.create_text(x,y1+15,text=f"{a:.1f}Y")
        canvas.create_line(*coords,fill="#2563eb",width=2)
        r=(chosen or {}).get("zero_curve_risk")
        if not r:return
        v=r["signed_krd_krw_per_bp"];left=width*.55;right=width-24;mid=height*.50;scale=max(1,max(abs(x) for x in v))
        canvas.create_text(left,12,anchor="w",text="선택 전략 · 만기별 순 KRD (원/bp)",fill="#0f172a")
        canvas.create_line(left,mid,right,mid,fill="#64748b")
        for i,(p,a) in enumerate(zip(r["pillars_years"],v)):
            x=left+(i+.5)*(right-left)/len(v);h=(height*.28)*a/scale
            canvas.create_rectangle(x-20,mid,x+20,mid-h,fill="#0891b2" if a>=0 else "#dc2626",outline="")
            canvas.create_text(x,mid-h-(12 if a>=0 else -12),text=f"{a:,.0f}")
            canvas.create_text(x,height-15,text=f"{p:.1f}Y")
    table.bind("<<TreeviewSelect>>",redraw);canvas.bind("<Configure>",redraw)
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
                selection=table.selection()
                for item in table.get_children():table.delete(item)
                for s in data["strategies"]:
                    name=s["strategy"];r=s.get("stats") or {};c=s.get("cost") or {}
                    table.insert("", "end",iid=name,values=(name,s["status"],f(s.get("z")),f(s.get("half_life_minutes")),s.get("quantities","—"),
                           f(r.get("parallel_bpv")),f((s.get("zero_curve_risk") or {}).get("independent_node_5bp_krw")),f(c.get("total_krw")),f(s.get("net_target_distance_krw")),f(sums[name]["net_closed_krw"])))
                if selection and table.exists(selection[0]):table.selection_set(selection[0])
                elif table.get_children():table.selection_set(table.get_children()[0])
                master_text.delete("1.0","end")
                master_text.insert("end",json.dumps(data.get("master_observation") or {"status":"no master observation"},ensure_ascii=False,indent=2))
                carry_text.delete("1.0","end")
                for k,b in data.get("basket_rp",{}).items():
                    if b and b.get("status")=="available":
                        carry_text.insert("end",f"{k} {b['contract']} | 이론가 {b['fair']:.4f} | 시장괴리 {b['basis_ticks']:.2f}tick | RP {b['repo_by_bond']}\n")
                    else:carry_text.insert("end",f"{k}: 바스켓 RP 검증 불가 {(b or {}).get('reason','')}\n")
                for k,b in data.get("cash_basis",{}).items():
                    if b.get("status")=="available":
                        carry_text.insert("end",f"{k} | spot {b['raw_spot_gap_bp']:+.2f}bp | carry {b['carry_shift_bp']:+.2f}bp | 커브 {b['curve_mismatch_bp']:+.2f}bp | 바스켓 잔차 {b['basket_residual_bp']:+.2f}bp\n")
                    else:carry_text.insert("end",f"{k}: {b.get('reason','unavailable')}\n")
                redraw()
        except queue.Empty:pass
        if state["latest"]:
            data=state["latest"];seconds=(datetime.now(timezone.utc)-dt(data["available_at"])).total_seconds()
            status.set(("과거/지연 로그 · " if seconds>65 else "RTD 로그 관찰 · ")+data["timestamp"]+" | PAPER ONLY")
        root.after(500,tick)
    def close():stop.set();root.destroy()
    root.protocol("WM_DELETE_WINDOW",close);root.after(500,tick);root.mainloop()
if __name__=="__main__":main()
