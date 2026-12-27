"""Read-only monitor for the exact Excel master; no order generation."""
from __future__ import annotations
import argparse,threading,queue,time
from pathlib import Path
from datetime import datetime,timezone
from curve_lab.master_rtd import MasterReader,MasterLog
from basis_engine import KST

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook",default="국채선물 호가창.xlsx");p.add_argument("--log-dir",default="data")
    a=p.parse_args()
    import tkinter as tk
    from tkinter import ttk,filedialog
    root=tk.Tk();root.title("KTB Curve Lab · Excel Master (관찰 전용)");root.geometry("1140x800")
    style=ttk.Style();style.theme_use("clam")
    head=ttk.Frame(root,padding=12);head.pack(fill="x")
    ttk.Label(head,text="국채선물 RTD 마스터",font=("맑은 고딕",19,"bold")).pack(anchor="w")
    status=tk.StringVar(value="원본 Excel을 먼저 열고 RTD 연결을 확인하세요.")
    ttk.Label(head,textvariable=status,foreground="#64748b",wraplength=1080).pack(anchor="w")
    bar=ttk.Frame(root,padding=8);bar.pack(fill="x")
    path=tk.StringVar(value=str(Path(a.workbook)))
    ent=ttk.Entry(bar,textvariable=path);ent.pack(side="left",fill="x",expand=True)
    def choose():
        f=filedialog.askopenfilename(filetypes=[("Excel","*.xlsx *.xlsm")])
        if f:path.set(f)
    browse=ttk.Button(bar,text="파일 선택",command=choose);browse.pack(side="left",padx=5)
    stop=threading.Event();messages=queue.Queue(maxsize=1);state={"last":None}
    def post(v):
        try:messages.get_nowait()
        except queue.Empty:pass
        try:messages.put_nowait(v)
        except queue.Full:pass
    def worker(pth):
        try:import pythoncom
        except ImportError:post(("error","pywin32 및 xlwings 설치 필요"));return
        pythoncom.CoInitialize()
        try:
            r=MasterReader(pth);log=MasterLog(a.log_dir)
            while not stop.is_set():
                t=time.monotonic()
                try:
                    row=r.read();saved=log.append(row);post(("ok",row,str(saved)))
                except Exception as exc:post(("error",str(exc)))
                stop.wait(max(0,1-(time.monotonic()-t)))
        finally:pythoncom.CoUninitialize()
    def start():
        start_button.configure(state="disabled");browse.configure(state="disabled");ent.configure(state="disabled")
        threading.Thread(target=worker,args=(path.get(),),daemon=True).start()
    start_button=ttk.Button(bar,text="1초 수집 시작",command=start);start_button.pack(side="left")
    top=ttk.Frame(root,padding=10);top.pack(fill="x")
    trees={};summary={}
    for i,tenor in enumerate(("3y","10y")):
        frame=ttk.LabelFrame(top,text="3년 선물 KBFA020" if tenor=="3y" else "10년 선물 KXFA020",padding=8);frame.grid(row=0,column=i,sticky="nsew",padx=5)
        top.columnconfigure(i,weight=1)
        cols=("side","level","price","qty","count")
        tr=ttk.Treeview(frame,columns=cols,show="headings",height=10)
        for k,label,w in zip(cols,("방향","호가","가격","잔량","건수"),(65,50,100,120,100)):
            tr.heading(k,text=label);tr.column(k,width=w,anchor="e" if k!="side" else "center")
        tr.tag_configure("ask",foreground="#2563eb");tr.tag_configure("bid",foreground="#b91c1c")
        tr.pack(fill="x");trees[tenor]=tr
        summary[tenor]=tk.StringVar(value="—")
        ttk.Label(frame,textvariable=summary[tenor],wraplength=490).pack(anchor="w",pady=7)
    lower=ttk.LabelFrame(root,text="현물·선물 상대가치 관찰",padding=12);lower.pack(fill="both",expand=True,padx=12,pady=5)
    cols=("metric","value","note")
    metrics=ttk.Treeview(lower,columns=cols,show="headings",height=9)
    for k,n,w in zip(cols,("지표","관찰값","해석"),(280,180,570)):
        metrics.heading(k,text=n);metrics.column(k,width=w,anchor="w")
    metrics.pack(fill="both",expand=True)
    ttk.Label(root,text="원천 호가시각·정확한 결제월·현물 종목코드·RP 없음 → 검증된 가상 주문 및 실주문 불가",foreground="#9a3412",wraplength=1080).pack(anchor="w",padx=12,pady=6)
    def fmt(x,n=2):return "—" if x is None else f"{x:,.{n}f}"
    def show(r):
        for tenor,tr in trees.items():
            for x in tr.get_children():tr.delete(x)
            for side,levels in (("ask",range(5,0,-1)),("bid",range(1,6))):
                for j in levels:
                    p=f"{tenor}_{side}{j}_"
                    tr.insert("","end",values=("매도" if side=="ask" else "매수",j,fmt(r[p+"price"]),fmt(r[p+"qty"],0),fmt(r[p+"count"],0)),tags=(side,))
            p=tenor+"_";summary[tenor].set(f"체결 {fmt(r[p+'trade_price'])}  |  잔량 OBI {fmt(r[p+'weighted_obi'],3)}  |  건수 OBI {fmt(r[p+'count_imbalance'],3)}\n외인 누적 순매수 {fmt(r[p+'foreign_net'],0)}  |  표준채 BPV {fmt(r[p+'standard_bpv_krw'],0)} 원/bp  |  호가구조 {'정상' if r[p+'book_valid'] else '미확인'}")
        for x in metrics.get_children():metrics.delete(x)
        rows=[
          ("현물 3·5·10년 (%)"," / ".join(fmt(r[f"cash_{n}y_yield_pct"],3) for n in (3,5,10)),"RTD 수익률 지표; 종목 미검증"),
          ("3s5s / 5s10s (bp)",fmt(r["cash_3s5s_bp"])+" / "+fmt(r["cash_5s10s_bp"]),"현물 커브"),
          ("3s10s (bp)",fmt(r["cash_spread_bp"]),"현물 10년 − 3년"),
          ("3s5s10s Belly (bp)",fmt(r["cash_3s5s10s_belly_bp"]),"5년 − 3/10년 명목만기 선형 보간"),
          ("선물 10년 − 3년 (bp)",fmt(r["futures_yield_spread_bp"]),"엑셀 RTD 수익률"),
          ("현물−선물 3년 / 10년 (bp)",fmt(r["3y_cash_minus_futures_yield_bp"])+" / "+fmt(r["10y_cash_minus_futures_yield_bp"]),"RP/바스켓 미조정, 차익 확정 아님"),
          ("10선 1계약당 3선 BPV 비율",fmt(r["f3_contracts_per_f10_bpv_proxy"],3),"표준채 가격 기반 관찰용 비율; 실제 바스켓 근사"),
          ("Excel 읽기 시간 (ms)",fmt(r["read_span_ms"],1),"로컬 관찰시각; 시장 원천 시각 아님"),
        ]
        for d in rows:metrics.insert("","end",values=d)
    def tick():
        try:
            v=messages.get_nowait()
            if v[0]=="error":state["last"]=None;status.set("RTD 연결 대기 / 데이터 사용 중지: "+v[1])
            else:
                row=v[1];show(row);state["last"]=datetime.fromisoformat(row["timestamp_utc"])
                status.set(f"로컬 관찰 {state['last'].astimezone(KST):%H:%M:%S}  ·  파일 {v[2]}  ·  RTD 원천시각 미제공")
        except queue.Empty:pass
        if state["last"] and (datetime.now(timezone.utc)-state["last"]).total_seconds()>4:status.set("로컬 관찰 지연 · 마지막 표시값 사용 중지")
        root.after(250,tick)
    root.protocol("WM_DELETE_WINDOW",lambda:(stop.set(),root.destroy()));root.after(250,tick);root.mainloop()
if __name__=="__main__":main()
