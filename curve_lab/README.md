# KTB Curve Lab — 독립 실전 연구용 (PAPER ONLY)

기존 Excel RTD 수집기/대시보드/주문 코드는 변경하지 않는다. 이 폴더는 별도의
64비트 Python 환경에서 기존 1초 로그를 읽는다. 실제 데이터로 검증하기 전에는
매매 추천 또는 무위험 차익거래로 간주하지 않는다.

## 실행 (Windows)
프로젝트 루트에서 Python 3.10 이상 64비트 및 Tk 설치 후:
```bat
py -3 -m venv .curve-venv
.curve-venv\Scripts\python -m pip install -r curve_lab\requirements.txt
.curve-venv\Scripts\python -m curve_lab.dashboard
```
별도 창에서 선물 `data/snapshots_enhanced.csv` (실제 수집 경로에 맞게 선택),
현물 `data/basis_hedge_cash.jsonl`, 현재 `basis_baskets.json`, 기존
`data/benchmark_versions` 폴더를 선택한다. 설정은 `curve_lab/config.example.json`
복사 후 실제 수수료 및 보수적 미체결/슬리피지/차입 비용 유보액을 입력한 파일을 선택.
원본 RTD 필드 중 계약 코드, source timestamp, firm, 가격 및 호가 잔량은 필수.
GUI는 1초마다 새로 추가된 행만 읽으며 30초 완료 봉 단위 판단. 파일 교체/회전,
새 종목 마스터 변경 시 재시작. 로그 지연 시 표시되며 새 봉이 없으면 신호를 갱신하지
않는다. 여러 거래일을 담은 로그도 처리 가능하지만 최초 로딩은 전체 로그를 읽는다.
기본 설정 비용 null이면 관찰만, 페이퍼 진입 불가. 0은 명시적 실제 비용이 없는
연구 시나리오일 때만 사용 (비용 누락 금지).

## v1 기본 7개 독립 포트폴리오 (v2는 12개)
- 3F10F_DV01: 3년/10년 표준채 수익률, 현재 가격의 대칭 1bp BPV로 수량 산정.
- 3F10F_MINVAR: 과거 수익률 변화의 공분산/분산 beta로 최소분산 헤지
  (분산과 방향 가드, 잔여 평행 BPV 제한 유지).
- 2s3s5s_FLY / 3s5s10s_FLY: 현재 실제 잔존만기를 사용, 날개/Belly signed BPV로
  평행 및 선형 기울기 노출 0을 목표로 정수 현물 lot 최적화.
- C3_F3 / C5_F3 / C10_F10: 지표 현물 한 종목과 선물 한 종목의 BPV 중립 근사.
  실제 현물 액면 및 선물 계약 수, 방향, 잔여 리스크, 호가 비용. 5년–3선은
  커브 불일치가 남는다. 선물 만기 정산수익률과 현물 지표수익률의 상대가치이며
  만기 수렴 보장/법적 무위험 arbitrage가 아니다.

### 모형
실제 dirty mid 및 쿠폰 날짜를 이용한 로그선형 할인곡선 bootstrap(4개 지표물)
→ zero/forward 금리, fixed-decay Nelson–Siegel 설명용 level/slope/curvature
→ 최근 과거 120개 완료 봉의 금리 변화 PCA(추정된 PC1~4, 명칭 강제하지 않음).
PCA node exposure는 지표 YTM 기준 근사치이며 정확한 key-rate duration/선물
정산 바스켓의 key-rate sensitivity가 아니다. 5bp 독립 leg 스트레스, 10bp
평행·steepening·twist 및 총/순 BPV 제약 표시. 현물 coupon/settlement는 실제 마스터
및 버전 이력 기반. 4개 지표물만으로 단기곡선이나 모든 구간을 정확히 식별할 수
없어 첫 구간 forward를 상수로 둔다.

시뮬레이션: 과거 봉만으로 평균/표준편차와 AR(1) 반감기 산정. 현재 BPV/헤지 수량
고정한 스프레드의 z-score, 목표까지 거리(1차 BPV 환산), bid/ask 왕복 교차비용,
명시적 수수료 및 패키지 reserve. 목표순거리 추정값은 예상 확정수익금이 아님.
2봉 연속 같은 방향·정수수량, 1.5배 비용 문턱, 반감기 제한, 네트 BPV/스트레스,
매수매도 호가 잔량, 현물 신규공매 시 차입잔량 확인. 다음 완료 봉에서 재확인 후
가상 진입, 목표/손절/최대보유 후 다음 봉 청산; 기본 최소 2분 보유(손절 예외),
2분 cooldown. 잔량 부족 청산, 데이터 누락/롤/세션 경계는 unresolved로 별도 표시하고
해당 전략 추가 진입 차단. 미결/미해결은 청산 손익에서 제외하되 반드시 별도 집계.
같은 시각 모든 leg가 체결되었다는 낙관적인 가정과 1초 snapshot 사이 주문/체결
불확실성이 존재한다. 5호가 체결 시뮬레이션은 v2에서 추가했으며 주문 우선순위, 부분체결,
실제 RP 조달·헤어컷·증거금·결제 및 대차 수수료의 계약별 경로는 포함하지 않는다.
현물/선물이 섞인 포지션은 당일 연구만; 당일 청산이 확인되지 않으면 unresolved.

## 리플레이
```bat
.curve-venv\Scripts\python -m curve_lab.cli --futures data\snapshots_enhanced.csv --cash data\basis_hedge_cash.jsonl --archive data\benchmark_versions --config curve_lab\config.example.json --output curve_report.json
```
선물만 있어도 두 선물 전략 가능. 실데이터 정렬/시간대 유지. 과거 행을 수정하지
않고 순차적으로 처리. 완료 마지막 봉/불완전 마지막 봉 구분, future cash join 금지.
JSON 결과에서 strategy별 청산손익, 미해결, 종결 건수, 승률, 실현 drawdown, 거래
단위 bid/ask 기록 및 현재 후보. 독립 가상 포트폴리오이므로 손익을 합산하지 말 것.
실전 전 최소 여러 거래일 walk-forward replay, 거래비용 증가 스트레스, 만기 교체일,
시장 이벤트별 결과, 미해결 건 및 실제 fill 비교 필요. 본 모형의 기본값은 검증 전
연구값이며 실데이터 최적값이 아니다. 외국인 거래 주체나 전략은 호가만으로 식별 불가.

## 학술 기반
- Litterman & Scheinkman (1991), Common Factors Affecting Bond Returns.
- Diebold & Li (2006), Forecasting the Term Structure of Government Bond Yields.
- MIT Sloan 15.433 Investments, Fixed Income: Duration and Convexity.
- Duffie & Kan (1996), A Yield-Factor Model of Interest Rates (추후 affine factor 모델 참고;
  이 버전에서 해당 모형을 직접 보정한 것은 아님).

## v2.0: 반복 연구 루프 (2026-12-27)
이 버전에서는 총 12개의 독립 가상 전략을 비교한다. 기존 7개에
`3F10F_KALMAN` (과거 yield-change random-walk beta Kalman 추정),
`C2_DUAL`, `C3_DUAL`, `C5_DUAL`, `C10_DUAL` (현물 1종목에 3선·10선
정수계약 EWMA 공분산 최적화) 추가. 두 선물 계약 수가 각각 0 또는 양/음이 될 수
있다. 공분산 shrinkage, 평행·기울기 페널티 및 정수 수량 상한 포함. 이 최적화는
수익률 변화 공분산과 만기 근사 slope 기준이며 PCA 세 요인 완전 중립을 보장하지 않는다.
Kalman 상태/노이즈 파라미터도 연구값이며 실제 국내 시장 보정은 미완료.

### 위험, RP, 체결
* Zero-curve key rate risk: 현물 dirty price에 constant z-spread 보정 후 실제
  현금흐름을 4개 실제 잔존만기 pillar별 ±1bp zero rate bump로 재평가.
  실제 바스켓 RP 평가가 유효하면 개별 바스켓 model-delta hedge-face로 선물 KRD를
  매핑한다. 유효하지 않으면 5% 표준채 proxy임을 표시. KRD는 진단 정보이고
  현재 진입 제한은 별도 기존 BPV/개별 leg stress 기반이다.
* 각 선물의 정확한 계약코드 및 바스켓에 대해 실제 RTD RP·haircut·단기조달금리·
  coupon 재투자·대차 비용을 기존 basis_engine으로 평가한다. spot gap + carry
  shift = forward gap = curve mismatch + basket residual. 이론가/괴리는 확정
  차익이 아니며, intraday roundtrip의 순손익은 실제 가상 진입·청산 VWAP와
  명시적 비용으로 계산한다 (만기까지의 RP 이자를 중복 적용하지 않는다).
* `require_basket_rp_for_mixed=true` 선택 시 현선물 혼합 전략은 실제 바스켓/
  현물 term RP가 확인되지 않으면 진입 차단 (기본값 false는 독립 intraday 상대가치
  연구 허용). 별도의 실거래 자금·증거금 확인 필요.
* 호가 5단계 가격/잔량이 유효하면 수량을 순차 소진해 VWAP 산출. 없으면 L1만
  사용. `depth_fraction`은 호가별 가용 잔량 비율, `max_book_levels`는
  소진 가능 호가 수, `extra_slippage_ticks_per_future_side`는 선물 편도 추가비용.
  주문 순위, 부분체결, 실제 시장충격/동시 체결 모델은 여전히 제외.
* `adverse_imbalance_threshold` 입력 시 선물 5호가 weighted imbalance가
  해당 주문 방향에 지나치게 불리하거나 미확인일 때 후보 차단. 기본 null(관찰만).
  외국인 주문 식별 아님.
* 현물 포함 전략의 진입/청산 판단 시간 (KST)은 설정 가능.
  기본 09:00~15:10 진입, 15:25부터 청산 요청. 거래소/장외 실제 거래시간
  또는 단축장 달력으로 인증된 시간이 아닌 보수적 연구 가정.
  청산은 다음 완료 봉; 거래 중단 시 unresolved로 남는다.

### 거래일별 자동 연구 루프
```bat
.curve-venv\Scripts\python -m curve_lab.walkforward --futures data\snapshots_enhanced.csv --cash data\basis_hedge_cash.jsonl --archive data\benchmark_versions --config curve_lab\config.example.json --train-days 5 --min-trades 5 --stress-ticks 1 --stress-depth 0.5
```
과거 5개 관측 KST 날짜의 각 독립 가상 전략으로 사전 정의한 6개 진입 Z/확인봉
조합을 평가. 미결·미해결 포함, 양의 청산손익 및 최소 거래 수 충족 조건을
통과한 후보 중 청산손익-일별 drawdown 합 기준으로 선택 후 다음 날짜의
독립 장부로만 OOS 평가. 같은 선택 설정의 비용 +1tick(편도)와 가용잔량 50%
스트레스 결과를 함께 산출. 선택 없는 날짜를 기록하고 중간 결과를 미래 선택에
섞지 않는다. 연속 운용이나 미결 carryover를 재현하는 것은 아니며, unresolved
일자가 있는 OOS 전략은 검토 가능으로 표시되지 않는다. 실데이터가 없으면
수익률/최적 조합/외국인 전략 성과를 주장하지 않는다.

참고: KRX 3년 및 10년 국채선물 상품명세(현금결제);
BIS, Margin leverage and vulnerabilities in US Treasury futures (2023)
(미국 시장의 RP 및 증거금 리스크 참고, 한국 전략의 직접 증거 아님);
Stanford MS&E 444 Kalman Filtering-EM Algorithm 강의자료(재귀 상태 추정).

## 2026-12-28: 사용자 Excel 마스터 직접 연결
첨부: `국채선물 호가창.xlsx` (CheckExpert RTD, `Sheet1` 및 `추가RTD`).
이 파일을 Excel에서 먼저 열고 RTD 로그인/실시간 표시를 확인한다.
`master_rtd_start.bat`을 실행해 해당 파일을 선택하고 **1초 수집 시작**.
같은 이름의 엑셀이 중복으로 열려 있으면 정확한 경로 지정 필요.
마스터 파일은 절대 수정/저장하지 않는다. 실제 수식 매핑을 연결 시 및 30초마다
검사하고 다른 필드/심볼/시트 구조면 중단한다. GUI 및 로그는 로컬 관찰값이며
Excel 자동 갱신 또는 캐시값의 진짜 장 시각을 보장하지 않는다.
기존 `curve_lab_start.bat`은 고급 위험/백테스트용. 신규 마스터 CSV
`data/master_rtd_YYYYMMDD.csv`를 연결하면 Excel 마스터 관찰 탭을 별도로 표시한다.
이전 수집기의 기존 CSV 형식은 그대로 둔다.

| 데이터 | 3년 | 10년 |
|---|---|---|
| 매도 5단계 건수/잔량/가격 | B2:D6 | J2:L6 |
| 매수 5단계 가격/잔량/건수 | D7:F11 | L7:N11 |
| 체결가 | G2 | O2 |
| 현물 수익률 | 추가RTD!B1 | 추가RTD!B2 |
| 외국인 누적 매수/매도 | 추가RTD!B3:B4 | 추가RTD!B7:B8 |
| 선물 수익률 | 추가RTD!B6 | 추가RTD!B10 |

현물 5년 수익률: 추가RTD!B11. 신규 화면에서 현물 3s5s/5s10s/3s10s 및
명목만기 가중 3s5s10s belly, 선물 표준채 BPV 비율, 잔량 OBI 및 건수 OBI,
외국인 누적 순매수 표시. 외국인 합산 집계는 주문별 실시간 거래 주체가 아니다.
RTD의 KBFA020/KXFA020은 원본 토픽 그대로 보존하며 정확한 만기월을 추정하지 않는다.
실제 국고채 BPV, 바스켓 RP, 12개 가상 매매 전략의 검증에는 추가로 실제
종목코드/결제월/쿠폰/호가/원천시각/firm/대차/RP 등 필요.
해당 필드가 없으면 거래 전략에 관찰값을 넘기지 않는다.

직접 수집 명령 (GUI 없이):
```bat
python -m curve_lab.master_rtd --workbook "C:\path\국채선물 호가창.xlsx" --log-dir data
```
xlwings+pywin32 및 Windows Desktop Excel 필요. 별도 GUI 없이 CLI와 GUI를 동시에
같은 로그 경로로 실행하지 말 것. 서로 다른 출력 경로 사용.
