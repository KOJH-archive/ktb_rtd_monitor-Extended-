"""Native Tk dashboard components; no browser, plotting or animation runtime."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

BG = "#eef2f6"
PANEL = "#ffffff"
INK = "#172b43"
MUTED = "#52657a"
LINE = "#dce4ec"
ACCENT = "#176b83"
WARN = "#9a5911"


class ValueLabel(tk.Label):
    """Avoid Tcl redraw/configure work when the displayed value is unchanged."""

    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        self._displayed = dict(kwargs)

    def config(self, cnf=None, **kwargs):
        if cnf is not None:
            return super().configure(cnf, **kwargs)
        changed = {key: value for key, value in kwargs.items() if self._displayed.get(key) != value}
        if changed:
            super().configure(**changed)
            self._displayed.update(changed)


def text(parent, value="", size=10, color=INK, bold=False, **kwargs):
    label = ValueLabel(parent, text=value, bg=parent.cget("bg"), fg=color,
                       font=("맑은 고딕", size, "bold" if bold else "normal"),
                       anchor="w", justify="left", wraplength=500, **kwargs)
    # Follow the containing panel, not the label's own requested size. Binding
    # to the label creates a geometry feedback loop on shrink-to-fit controls.
    padding = parent.winfo_pixels(parent.cget("padx"))
    parent.bind("<Configure>", lambda event: label.config(
        wraplength=max(80, event.width - 2 * padding - 12)), add="+")
    return label


def panel(parent, title, subtitle=None):
    frame = tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1, padx=18, pady=12)
    text(frame, title, 11, bold=True).pack(fill="x")
    if subtitle:
        text(frame, subtitle, 9, MUTED).pack(fill="x", pady=(3, 8))
    return frame


def row_label(parent, value="", **kwargs):
    label = text(parent, value, **kwargs)
    label.pack(fill="x", pady=5)
    return label


def scroll_page(notebook, title):
    outer = tk.Frame(notebook, bg=BG)
    notebook.add(outer, text=title)
    canvas = tk.Canvas(outer, bg=BG, highlightthickness=0)
    scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    scrollbar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    canvas.configure(yscrollcommand=scrollbar.set)
    page = tk.Frame(canvas, bg=BG, padx=1, pady=10)
    item = canvas.create_window((0, 0), window=page, anchor="nw")
    canvas.bind("<Configure>", lambda event: canvas.itemconfigure(item, width=event.width))
    page.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
    # Toplevel bind runs only for events belonging to this dashboard. Scope the
    # scroll to the page under the pointer, including labels nested inside it.
    def wheel(event):
        widget = event.widget
        while widget is not None:
            if widget is outer:
                if page.winfo_height() > canvas.winfo_height():
                    canvas.yview_scroll(-int(event.delta / 120), "units")
                break
            widget = getattr(widget, "master", None)
    notebook.winfo_toplevel().bind("<MouseWheel>", wheel, add="+")
    return page


def build_dashboard(view):
    view.title("KTB | 국채선물 모니터")
    view.geometry("1180x800")
    view.minsize(960, 720)
    view.configure(bg=BG)
    style = ttk.Style(view)
    style.theme_use("clam")
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", font=("맑은 고딕", 10), padding=(18, 9),
                    background="#e3eaf1", foreground=MUTED)
    style.map("TNotebook.Tab", background=[("selected", PANEL)], foreground=[("selected", ACCENT)])

    shell = tk.Frame(view, bg=BG, padx=22, pady=14)
    shell.pack(fill="both", expand=True)
    header = tk.Frame(shell, bg=BG)
    header.pack(fill="x")
    text(header, "KTB  /  국채선물 모니터", 19, bold=True).pack(side="left", fill="x", expand=True)
    tk.Button(header, text="가격 알림 설정", command=view.open_alert_editor,
              bg=ACCENT, fg="white", activebackground="#12566b", activeforeground="white",
              relief="flat", font=("맑은 고딕", 10), padx=16, pady=6, cursor="hand2").pack(side="right")
    view.status = text(shell, "수집 데이터 대기", 9, MUTED)
    view.status.pack(fill="x", pady=(6, 12))

    cards = tk.Frame(shell, bg=BG)
    cards.pack(fill="x")
    view.kpis = {}
    definitions = (("3y_trade_price", "3년 선물", "최근 체결가 · pt"),
                   ("10y_trade_price", "10년 선물", "최근 체결가 · pt"),
                   ("futures_yield_spread_bp", "선물 수익률 차", "10년 − 3년 · bp"),
                   ("cash_spread_bp", "현물 금리차", "10년 − 3년 · bp"))
    for column, (key, title, unit) in enumerate(definitions):
        cards.columnconfigure(column, weight=1, uniform="kpi")
        card = panel(cards, title)
        card.grid(row=0, column=column, sticky="nsew", padx=(0 if column == 0 else 8, 0))
        value = ValueLabel(card, text="—", bg=PANEL, fg=INK, anchor="w", font=("Segoe UI", 26, "bold"))
        value.pack(fill="x", pady=(5, 0))
        text(card, unit, 9, MUTED).pack(fill="x")
        view.kpis[key] = value

    view.decision = text(shell, "데이터 대기", 11, ACCENT, True, padx=12, pady=9)
    view.decision.pack(fill="x", pady=(10, 8))
    notebook = ttk.Notebook(shell)
    notebook.pack(fill="both", expand=True)
    view.notebook = notebook
    pages = []
    for title in ("금리차 위치", "외국인 수급", "변동성 · 위험", "호가 · 비용", "현선물 베이시스"):
        pages.append(scroll_page(notebook, title))
    curve_page, foreign_page, risk_page, book_page, basis_page = pages

    curve = panel(curve_page, "현물 10년 − 3년 금리차", "최근 체결수익률 차이 · bp · 수집시각 기준")
    curve.pack(fill="x")
    view.curve_position = row_label(curve, "현물 RTD 데이터 대기", size=11, color=ACCENT, bold=True)
    view.curve_trend = row_label(curve, "5·15분 변화: 기준 데이터 대기", size=10)
    row_label(curve, "5분·60분 위치는 완료된 각 분의 마지막 관측값과 비교합니다.\n"
              "추세는 최근 변화 방향만 표시하며, 미래 방향이나 적정가를 예측하지 않습니다.",
              size=9, color=MUTED)

    risk_page.columnconfigure(0, weight=1, uniform="risk")
    risk_page.columnconfigure(1, weight=1, uniform="risk")
    vol = panel(risk_page, "01  변동성 관측", "완료된 1분 가격 변화 기준")
    vol.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
    view.volatility = row_label(vol, "준비 중", size=13, color=ACCENT, bold=True)
    row_label(vol, "합성 RV = 10Y mid − β × 3Y mid\n가격 수준의 Z-score와 별도로 계산합니다.", size=9, color=MUTED)
    sizing = panel(risk_page, "02  위험예산 · 수량", "현재 구현 상태")
    sizing.grid(row=0, column=1, sticky="nsew")
    view.sizing = row_label(sizing, "일별 현물금리·위험예산 입력 대기", size=11, color=WARN, bold=True)
    row_label(sizing, "현물금리 변화와 입력 DV01로 만든 연구용 손익 대용치입니다.\n"
              "선물 실현손익·운용 권장 수량으로 사용하지 않습니다.", size=9, color=MUTED)
    hedge = panel(risk_page, "03  DV01 헤지 · 한도")
    hedge.grid(row=1, column=0, columnspan=2, sticky="ew", pady=8)
    view.risk = row_label(hedge, view._risk_text(), size=10)
    signal = panel(risk_page, "04  상대가격 이탈 관측", "안정형 판단은 5초 완료 구간·고정 목표 기준; 기존 Z-score는 참고")
    signal.grid(row=2, column=0, columnspan=2, sticky="ew")
    view.fast_rv = row_label(signal, "빠른 RV: 대기", size=10)
    view.core_rv = row_label(signal, "주 RV: 대기", size=10, bold=True)
    view.stable_detail = row_label(signal, "안정형 RV 상태: 준비 중", size=10, color=ACCENT, bold=True)
    view.window_note = row_label(signal, "60분 기준은 장중 관측용이며 수일·수주 적정가 기준은 없습니다.", size=9, color=MUTED)

    flow = panel(foreign_page, "외국인 관측 가격대", "누적 매수·매도 증가량에 당시 체결가를 결합한 추정치입니다.")
    flow.pack(fill="x")
    view.foreign_3y = row_label(flow, "3Y 외국인: 데이터 대기", size=11)
    tk.Frame(flow, bg=LINE, height=1).pack(fill="x", pady=10)
    view.foreign_10y = row_label(flow, "10Y 외국인: 데이터 대기", size=11)
    row_label(flow, "관측 시작 이전 거래는 평균에 포함되지 않습니다. 외국인별 체결·잔고 원천이 없어\n"
              "실제 평균체결가·보유원가·미결제 포지션은 산출할 수 없습니다.", size=9, color=MUTED)
    market = panel(foreign_page, "데이터 연결 · 가격차")
    market.pack(fill="x", pady=10)
    view.market_spreads = row_label(market, "추가 RTD 대기", size=10)

    book = panel(book_page, "호가 상세", "호가잔량은 체결 수급과 구분해서 봅니다.")
    book.pack(fill="x")
    view.labels = {}
    for column, name in enumerate(("항목", "3년", "10년", "의미")):
        book.columnconfigure(column, weight=1 if column < 3 else 2)
    # Inner table keeps grid and pack geometry managers in separate containers.
    grid = tk.Frame(book, bg=PANEL)
    grid.pack(fill="x")
    for column, name in enumerate(("항목", "3년", "10년", "의미")):
        grid.columnconfigure(column, weight=1 if column < 3 else 2)
        text(grid, name, 9, MUTED, True).grid(row=0, column=column, sticky="ew", pady=(0, 6))
    entries = (("mid", "중간 호가", "최우선 매수·매도 중간값"),
               ("spread", "호가 간격", "최우선 매도 − 매수 · pt"),
               ("obi", "잔량 불균형", "+ 매수잔량 우위 / − 매도잔량 우위"),
               ("weighted_obi", "가중 불균형", "가까운 호가의 잔량에 높은 가중치"),
               ("microprice", "잔량 가중가격", "최우선 호가 잔량 기반 가격"),
               ("bid_depth", "매수 총잔량", "5단계 합계 · 계약"),
               ("ask_depth", "매도 총잔량", "5단계 합계 · 계약"))
    for index, (key, title, hint) in enumerate(entries, 1):
        text(grid, title, 10).grid(row=index, column=0, sticky="ew", pady=3)
        for column, name in enumerate(("3y", "10y"), 1):
            label = ValueLabel(grid, text="—", bg=PANEL, fg=INK, anchor="e", font=("Consolas", 11))
            label.grid(row=index, column=column, sticky="ew", padx=(0, 20), pady=3)
            view.labels[(name, key)] = label
        text(grid, hint, 9, MUTED).grid(row=index, column=3, sticky="ew")
    detail = panel(book_page, "호가 압력 · 비용 · 수동 적정가")
    detail.pack(fill="x", pady=(8, 0))
    view.flow = row_label(detail, "호가 압력: 대기", size=9)
    view.cost = row_label(detail, "비용필터: 대기", size=9)
    view.basis = row_label(detail, "수동 적정가: 미설정", size=9)

    single = panel(basis_page, "개별 채권 × 선물 BPV 헤지", "현물 액면 기준 · 종목별 독립 계산 · RP/나머지 바스켓 불필요")
    single.pack(fill="x", pady=(0, 8))
    controls = tk.Frame(single, bg=PANEL)
    controls.pack(fill="x")
    text(controls, "현물 액면 (억원)", 10).pack(side="left")
    view.hedge_face_eok = tk.StringVar(master=view, value="1")
    ttk.Entry(controls, textvariable=view.hedge_face_eok, width=10).pack(side="left", padx=8)
    view.single_hedge = row_label(single, "개별 현물 및 선물 호가 대기", size=10)
    row_label(single, "현물 매수 → 선물 매도 (역거래는 반대). 정수 계약수는 절대 잔여 BPV 최소화. "
              "평행 금리변동 가정이며 커브/베이시스·RP 위험은 남습니다.", size=9, color=MUTED)

    curve_risk = panel(basis_page, "지표물 · 커브 불일치 · 주문 티켓", "지표 별칭 2y/3y/5y/10y 자동 전환 또는 명시적 종목코드 · 키레이트 BPV 모형")
    curve_risk.pack(fill="x", pady=(0, 8))
    selectors = tk.Frame(curve_risk, bg=PANEL)
    selectors.pack(fill="x")
    view.curve_bond = tk.StringVar(master=view, value="3y")
    view.curve_tenor = tk.StringVar(master=view, value="3y")
    view.curve_mode = tk.StringVar(master=view, value="single")
    view.curve_side = tk.StringVar(master=view, value="buy_cash")
    for label,var,values in (("지표/종목",view.curve_bond,None),("기준선물",view.curve_tenor,("3y","10y")),
                            ("헤지",view.curve_mode,("single","dual")),("방향",view.curve_side,("buy_cash","sell_cash"))):
        text(selectors,label,9).pack(side="left",padx=(0,3))
        widget=ttk.Entry(selectors,textvariable=var,width=9) if values is None else ttk.Combobox(selectors,textvariable=var,values=values,width=10,state="readonly")
        widget.pack(side="left",padx=(0,8))
    view.curve_detail = row_label(curve_risk,"지표물 및 선물 호가 대기",size=10)
    ttk.Button(curve_risk,text="주문 티켓 저장 (전송 없음)",command=view._save_hedge_ticket).pack(anchor="w",pady=4)
    row_label(curve_risk,"실제 주문 API 미연결. 티켓은 최신 실행 가능 잔량·위험 한도 충족 시에만 생성. 커브 보정치는 적정가/확정 수익 아님.",size=9,color=MUTED)

    arb = panel(basis_page, "결제 바스켓 · RP 적정가 참고", "전체 바스켓 동시 거래 가정의 모형 비교 — 개별 채권 거래 신호 아님")
    arb.pack(fill="x")
    view.basket_basis = row_label(arb, "바스켓/RP 데이터 미연결", size=11)
    row_label(arb, "모델 환산 괴리 및 1차 델타 헤지 액면입니다. 확정 차익/자동 주문 아님.\n"
                  "원천 호가·RP가 지연되거나 계약월이 불일치하면 계산을 차단합니다.", size=9, color=MUTED)
    footer = tk.Frame(shell, bg=BG)
    footer.pack(fill="x", pady=(8, 0))
    view.alert_status = text(footer, view._alert_summary(), 9, ACCENT)
    view.alert_status.pack(side="left", fill="x", expand=True)
    text(footer, "의사결정 지원  ·  자동 주문 없음", 9, MUTED).pack(side="right")

