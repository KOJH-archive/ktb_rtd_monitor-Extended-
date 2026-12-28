"""Read ONLY the supplied CheckExpert RTD master workbook; 1-second observations.
No source-time, firmness, contract identity, cash prices or RP are inferred."""
from __future__ import annotations
import argparse,csv,math,re,time
from pathlib import Path
from datetime import datetime,timezone
from basis_engine import KST,standard_price
from single_bond_hedge import standard_yield,bpv

ALIASES={"3y":"KBFA020","10y":"KXFA020"}
EXTRA=(
 ("cash_3y_yield_pct","15175","KTBS03*161"),("cash_10y_yield_pct","15175","KTBS10*161"),
 ("3y_foreign_buy","17967^11","*017"),("3y_foreign_sell","17966^11","*017"),
 ("3y_extra_trade_price","15001","KBFA020"),("3y_futures_yield_pct","15175","KBFA020"),
 ("10y_foreign_buy","17967^11","*016"),("10y_foreign_sell","17966^11","*016"),
 ("10y_extra_trade_price","15001","KXFA020"),("10y_futures_yield_pct","15175","KXFA020"),
 ("cash_5y_yield_pct","15175","KTBS05*161"),
)

def formula(field,symbol):return f'=RTD("checkexpert.rtd",,"{field}","{symbol}")'.lower()
def canonical(s):
    return re.sub(r"\s+","",str(s)).lower().replace("=_xlfn.rtd(","=rtd(")

def validate_layout(book,extra):
    """Verify live formulas, not cached values; fail closed if layout/topic changes."""
    for tenor,o in (("3y",0),("10y",8)):
        alias=ALIASES[tenor]
        for j in range(5):
            for idx,field in ((0,14595-4*j),(1,14515-j),(2,14505-j)):
                if canonical(book[j][o+idx])!=formula(field,alias):raise ValueError(f"{tenor} ask mapping changed at row {j+2}")
            for idx,field in ((2,14531+j),(3,14541+j),(4,14581+4*j)):
                if canonical(book[j+5][o+idx])!=formula(field,alias):raise ValueError(f"{tenor} bid mapping changed at row {j+7}")
        for idx,field in ((0,14625),(1,14621),(3,14623),(4,14627)):
            if canonical(book[10][o+idx])!=formula(field,alias):raise ValueError(f"{tenor} summary mapping changed")
        if canonical(book[0][o+5])!=formula(15001,alias):raise ValueError(f"{tenor} last mapping changed")
    for i,(_,field,symbol) in enumerate(EXTRA):
        if canonical(extra[i][0])!=formula(field,symbol):raise ValueError(f"추가RTD B{i+1} mapping changed")

def number(v,positive=False,integer=False):
    if isinstance(v,bool) or v is None:return None
    try:x=float(v)
    except (TypeError,ValueError):return None
    if not math.isfinite(x) or (positive and x<=0) or (integer and (x<0 or not x.is_integer())):return None
    return int(x) if integer else x

def parse_master(book,extra,now,read_span_ms=0.):
    if len(book)!=11 or any(len(r)!=14 for r in book) or len(extra)!=11:raise ValueError("unexpected master shape")
    row={"timestamp_utc":now.isoformat(),"source":"checkexpert_excel_master","read_span_ms":read_span_ms,
         "verification":"OBSERVATION_ONLY_NO_SOURCE_TIME_OR_EXACT_CONTRACT"}
    for tenor,o in (("3y",0),("10y",8)):
        p=tenor+"_"
        row[p+"rtd_symbol"]=ALIASES[tenor]
        for field in ("contract","book_time","book_firm"):row[p+field]=""
        row[p+"trade_price"]=number(book[0][o+5],True)
        for side in ("bid","ask"):
            for level in range(1,6):
                r=book[5-level] if side=="ask" else book[4+level]
                # Ask level 1 row 6 (index 4), level 5 row 2 (index 0).
                qty=1 if side=="ask" else 3;count=0 if side=="ask" else 4
                row[f"{p}{side}{level}_price"]=number(r[o+2],True)
                row[f"{p}{side}{level}_qty"]=number(r[o+qty],integer=True)
                row[f"{p}{side}{level}_count"]=number(r[o+count],integer=True)
            row[p+side+"_reported_total_qty"]=number(book[10][o+(1 if side=="ask" else 3)],integer=True)
            row[p+side+"_reported_total_count"]=number(book[10][o+(0 if side=="ask" else 4)],integer=True)
            row[p+"best_"+side]=row[p+side+"1_price"]
        bp=[row[f"{p}bid{i}_price"] for i in range(1,6)];ap=[row[f"{p}ask{i}_price"] for i in range(1,6)]
        bq=[row[f"{p}bid{i}_qty"] for i in range(1,6)];aq=[row[f"{p}ask{i}_qty"] for i in range(1,6)]
        bc=[row[f"{p}bid{i}_count"] for i in range(1,6)];ac=[row[f"{p}ask{i}_count"] for i in range(1,6)]
        good=all(x is not None for x in bp+ap+bq+aq) and bp[0]<ap[0] and all(a>b for a,b in zip(bp,bp[1:])) and all(a<b for a,b in zip(ap,ap[1:]))
        row[p+"book_valid"]=bool(good)
        for k in ("mid","spread","obi","weighted_obi","count_imbalance","microprice","standard_yield_pct","standard_bpv_krw"):row[p+k]=None
        if good:
            w=(1.,.8,.6,.4,.2);b=sum(bq);a=sum(aq);wb=sum(x*y for x,y in zip(w,bq));wa=sum(x*y for x,y in zip(w,aq))
            row[p+"mid"]=(bp[0]+ap[0])/2;row[p+"spread"]=ap[0]-bp[0]
            row[p+"obi"]=(b-a)/(b+a) if b+a else None
            row[p+"weighted_obi"]=(wb-wa)/(wb+wa) if wb+wa else None
            row[p+"microprice"]=(ap[0]*bq[0]+bp[0]*aq[0])/(bq[0]+aq[0]) if bq[0]+aq[0] else None
            if all(x is not None for x in bc+ac) and sum(bc)+sum(ac):
                row[p+"count_imbalance"]=(sum(bc)-sum(ac))/(sum(bc)+sum(ac))
            try:
                y=standard_yield(tenor,row[p+"mid"]);row[p+"standard_yield_pct"]=y
                row[p+"standard_bpv_krw"]=bpv(lambda r:standard_price(tenor,r),y)
            except ValueError:pass
    for i,(key,_,_) in enumerate(EXTRA):
        row[key]=number(extra[i][0],positive="yield" in key or "price" in key,integer="foreign" in key)
    def gap(a,b):
        x,y=row.get(a),row.get(b)
        return (x-y)*100 if x is not None and y is not None else None
    for tenor in ALIASES:
        p=tenor+"_";a,b=row[p+"foreign_buy"],row[p+"foreign_sell"]
        row[p+"foreign_net"]=a-b if a is not None and b is not None else None
        row[p+"cash_minus_futures_yield_bp"]=gap("cash_"+tenor+"_yield_pct",p+"futures_yield_pct")
    row["cash_3s5s_bp"]=gap("cash_5y_yield_pct","cash_3y_yield_pct")
    row["cash_5s10s_bp"]=gap("cash_10y_yield_pct","cash_5y_yield_pct")
    row["cash_spread_bp"]=gap("cash_10y_yield_pct","cash_3y_yield_pct")
    a,b,c=(row[f"cash_{n}y_yield_pct"] for n in (3,5,10))
    row["cash_3s5s10s_belly_bp"]=(b-(5*a+2*c)/7)*100 if None not in (a,b,c) else None
    row["futures_yield_spread_bp"]=gap("10y_futures_yield_pct","3y_futures_yield_pct")
    a,b=row["3y_standard_bpv_krw"],row["10y_standard_bpv_krw"]
    row["f3_contracts_per_f10_bpv_proxy"]=b/a if a and b else None
    return row

class MasterReader:
    def __init__(self,path):
        self.path=Path(path);self.book=None
    def connect(self):
        import xlwings as xw
        matches=[]
        for app in xw.apps:
            for b in app.books:
                if self.path.is_absolute() or self.path.parent!=Path("."):
                    if Path(b.fullname).resolve()==self.path.resolve():matches.append(b)
                elif b.name.casefold()==self.path.name.casefold():matches.append(b)
        if len(matches)!=1:raise RuntimeError("엑셀에서 지정한 마스터 파일을 하나만 열어 주세요 (RTD 연결 필요).")
        self.book=matches[0]
        self.last_check=0.
    def read(self):
        try:
            if self.book is None:self.connect()
            base=self.book.sheets["Sheet1"].range("B2:O12");extra=self.book.sheets["추가RTD"].range("B1:B11")
            if time.monotonic()-self.last_check>=30:
                x=extra.formula
                validate_layout(base.formula,[[v] for v in x] if x and not isinstance(x[0],(list,tuple)) else x)
                self.last_check=time.monotonic()
            start=time.monotonic();b=base.options(ndim=2).value;e=extra.options(ndim=2).value
            return parse_master(b,e,datetime.now(timezone.utc),(time.monotonic()-start)*1000)
        except Exception:
            self.book=None;raise

class MasterLog:
    def __init__(self,directory):self.directory=Path(directory)
    def append(self,row):
        self.directory.mkdir(parents=True,exist_ok=True)
        date=datetime.fromisoformat(row["timestamp_utc"]).astimezone(KST).strftime("%Y%m%d")
        path=self.directory/f"master_rtd_{date}.csv"
        exists=path.exists() and path.stat().st_size>0
        if exists:
            with path.open(encoding="utf-8-sig",newline="") as f:
                if next(csv.reader(f),None)!=list(row):raise ValueError("master log schema mismatch; choose a new output directory")
        with path.open("a",encoding="utf-8",newline="") as f:
            w=csv.DictWriter(f,fieldnames=list(row))
            if not exists:w.writeheader()
            w.writerow(row)
        return path

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workbook",default="국채선물 호가창.xlsx");p.add_argument("--log-dir",default="data")
    a=p.parse_args();reader=MasterReader(a.workbook);log=MasterLog(a.log_dir)
    import pythoncom
    pythoncom.CoInitialize()
    try:
        while True:
            t=time.monotonic()
            try:
                row=reader.read();path=log.append(row)
                print(row["timestamp_utc"],row["cash_spread_bp"],row["f3_contracts_per_f10_bpv_proxy"],path,flush=True)
            except Exception as exc: print("RTD 대기:",exc,flush=True)
            time.sleep(max(0,1-(time.monotonic()-t)))
    except KeyboardInterrupt:pass
    finally:pythoncom.CoUninitialize()
if __name__=="__main__":main()
