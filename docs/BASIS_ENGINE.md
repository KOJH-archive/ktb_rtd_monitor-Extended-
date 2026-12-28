# 현선물 바스켓/RP 연구 엔진

2026-12-27. 기존 자동주문 없는 KTB RTD 대시보드에 독립 베이시스 탭과 동일 계산 엔진을 사용하는 시간순 replay를 추가했다.

## 계약과 방법론

2026년 12월물 및 2027년 3월/6월물 3Y,10Y 결제기준채권은 basis_baskets.json에 계약월별로 등록했다. 실제 지정 종목/쿠폰은 2026-06-16, 09-15, 12-15 KRX 발표 보도 기반이다:
- https://www.krx.co.kr/contents/OPN/01/01040501/OPN01040501.jsp
- https://open.krx.co.kr/contents/OPN/01/01040503/OPN01040503.jsp
- https://www.hankyung.com/article/2026091560646
- https://www.seoulfn.com/news/articleView.html?idxno=645857
- https://global.krx.co.kr/contents/GLB/02/0201/0201040501/GLB0201040501.jsp
- https://main.krxverse.co.kr/krx-academy/derivative/easytoknow

채권의 만기일·ISIN은 KRX 및 공개 채권 기본정보를 교차 확인했다. 정규 세 번째 화요일 및 익일 결제일은 정규 일정 기준으로 설정했으며 거래소 공식 공휴일·채권 원리금 일정 검증은 운용 전 필요하다. 이전 계약은 당시 지정 바스켓과 상장/거래/결제일을 별도 마스터로 추가한다. 연속 심볼을 계약월로 추정하지 않는다.

채권 1개당:
- clean price는 실제 경과이자를 더해 dirty price로 변환한다. yield_pct는 호가 방향별 수익률을 반기복리 및 첫 이자기간 단리 일할 방식으로 환산.
- 매입 자금조달률 = (1-haircut) × 해당 종목의 term RP + haircut × 자기/무담보 조달률.
- 선도 dirty = dirty × (1+r × 일수/365) − 만기 전 쿠폰의 미래가치.
- 공매도 측은 매각대금의 실제 운용률, 대차 수수료, 쿠폰 보상 반영. 모델상 대차 수수료 기준은 초기 dirty 가격.
- 선도 dirty 가격을 이분법으로 선도 YTM으로 역산. 지정채권 선도 YTM 산술평균을 5% 표준채권(3년/10년)에 대입.
- 양방향 모형 환산 가격과 선물 bid/ask 차이에서 사용자가 지정한 추가비용/준비금 차감. 잔량 및 대차가능 액면을 적용한 후보 최대 계약 수. RP와 대차 조건은 결제일까지 확보된 조건을 요구.
- 1차 현물 헤지액면은 표준채권 가격의 개별 현물 dirty 가격에 대한 수치 미분 × 계약액면. 만기까지 지급일·정산가격·채권 간 금리차·비선형 위험 때문에 확정 차익이 아니다.

날짜 기준 ACT/365 단리 flat term, 쿠폰은 정규 반기 미조정 일정, 현물 결제일/선물 fixing 날짜 구분. 명시적 만기 funding 입력을 요구하나 실제 RP 계약/대차 약정은 외부에서 확인해야 한다. 공식 KRX 고시 이론가와 검산할 데이터가 없어 산식 일치 및 가격 반올림은 미인증. 국내선물 현금결제이므로 미국 CTD 공식 사용하지 않음.

## 실제 데이터 연결 (CHECK/Excel)

기존 workbook에 BasisRTD 시트를 만들고 다음 명령으로 생성한 빈 템플릿을 A1부터 붙여넣는다:
    .\.venv32\Scripts\python.exe basis_rtd_collector.py --template basis_rtd_template.csv

템플릿은 실제 채권코드와 계약월만 채움. 만료 계약의 행은 실시간 시트에서 비워둔다. 나머지는 CHECK/코스콤 또는 내부 시장데이터의 RTD 필드/실행 가능한 RP 약정과 연결해야 한다. 벤더 필드 ID는 미확인이라 임의 생성하지 않았다.

- contract: KTB3F2703 등 거래소 계약월 명칭. bond_code: 26-5 등 종목.
- spot_settlement: 해당 현물 결제일 YYYY-MM-DD.
- timestamp, funding_timestamp: 원천 관측 및 RP 조건 확인 시각, timezone 포함 ISO8601. Excel datetime 셀은 KST로 읽음(PC/벤더 시간 확인 필수). 단순 현재 시각을 RTD 원천 시각으로 대체하지 말 것.
- quote_kind: clean, dirty, yield_pct. yield_pct에서 bid는 현물 매수호가(price bid)의 YTM(일반적으로 숫자가 더 큼), ask는 현물 매도호가(price ask)의 YTM. 가격은 액면 100당 포인트, 수익률/금리는 % 숫자.
- bid_face, ask_face, borrow_face: 실행 가능 액면 원. firm: 실제 거래 가능 호가 true. 단순 평가수익률은 false.
- funding_through: 선물 cash settlement까지 확보된 기간. repo_pct: 매입 RP 조달률, haircut_fraction: 0~1, haircut_funding_pct: haircut 비용, short_proceeds_pct: 공매도 담보 매각대금 실제 수익률, borrow_fee_pct: 대차료 연율, reinvest_pct: 쿠폰 운용률. 공매도 불가이면 borrow_face=0. 필요 조건 미확인 시 빈칸.

수집기:
    .\.venv32\Scripts\python.exe basis_rtd_collector.py --output data/basis_cash.jsonl

기존 수집기의 extra_settings.json bindings에 실제 계약 식별자/원천 order-book timestamp/firm 상태 셀을 추가:
3y_contract, 10y_contract, 3y_book_time, 10y_book_time, 3y_book_firm, 10y_book_firm.
예: {"sheet":"추가RTD","cell":"B11"} (실제 주소 확인 후 설정, 임의 주소 사용 금지). 시간은 Excel에서 ISO8601 문자열로 제공. firm은 true/1. 기존 로그와 열 구성이 달라질 수 있어 새 날짜 또는 별도 output-dir로 전환. 대시보드는 프로젝트 data의 오늘 파일을 읽으므로 이전 파일은 보존한 뒤 전환. 기본 기능은 변경 없음.

basis_config.example.json을 data/basis_config.json으로 복사하여 실제 round-trip 추가비용(틱) 및 스트레스 reserve(틱)를 입력. null 상태에서는 미판정.
기존 대시보드 시작 → 현선물 베이시스 탭. 원천시각 3초 초과, RP 조건 1시간 초과, 시간 역전/교차호가/불완전 바스켓/계약월 불일치/비실행 호가/만기 당일에 미판정. 현물 JSONL과 기존 선물 CSV의 as-of 연결은 미래 데이터를 사용하지 않음. 데이터 공급 조건이 충족될 때만 표시.

## 개별 현물 × 선물 실시간 BPV 헤지

실거래 단위는 바스켓 전체가 아니라 현물 종목 하나와 거래 대상 선물이다. 대시보드 현선물 베이시스 탭 상단에서 계약별 바스켓 구성 종목을 각각 독립적으로 조회한다. 필요 현물 액면(억원)을 입력하면 다음 계산을 자동 갱신한다.

- 현물 BPV/억 = (가격(YTM−1bp) − 가격(YTM+1bp)) ÷ 2 × 1,000,000 (원/bp). 현물 clean/dirty/yield 호가를 실제 결제일 기준 dirty mid와 YTM으로 변환.
- 선물 BPV/계약: 실제 선물 최우선 호가 mid에서 5% 정규 반기 표준채권(3년 또는 10년)의 내재수익률 역산 후 동일 ±1bp 재가격. KRX 상품 사양(액면 1억원, 승수 100만) 기준.
- 이론 선물 계약수 = 현물 BPV/억 × 액면 억원 ÷ 선물 BPV/계약. 가장 가까운 정수(정확히 절반이면 올림)와 잔여 BPV(현물 매수·선물 매도 기준, 역거래는 부호 반대)를 표시. 주문 가능 수량이 아니며 현물 시장가치가 아니라 액면 기준.
- 현물 종목별 원천 firm 호가·결제일과 동일 선물 계약의 최신 firm 호가가 필요. RP, 다른 바스켓 호가, 비용 설정 없이 BPV만 계산 가능. 지연(3초), 시간 역전, 계약 불일치, 교차호가, 미확인 호가는 미판정. 개별 호가 스트림은 `data/basis_hedge_cash.jsonl`에 별도 저장되므로 기존 전 바스켓 파일의 검증은 완화하지 않는다.
- 같은 BasisRTD 시트를 사용하되 BPV 계산만 할 때는 contract, bond_code, spot_settlement, timestamp, quote_kind, bid, ask, firm 열만 연결하면 된다. 수집기는 기본적으로 두 스트림을 1초 주기로 관측한다. 기존 실행 배치는 선물 heartbeat 1초로 조정(실제 원천 갱신 시각은 공급자 확인). 기존 수집기 수동 실행 시 `--heartbeat-seconds 1` 사용. 두 스트림은 관측 시각 기준 backward join을 사용.
- 평행 금리변동 1차 헤지일 뿐이며 개별 채권의 curve/key-rate, spread, repo, 잔존 만기, 결제 바스켓 차이는 손익에 남는다. 기존 전체 바스켓 모형 백테스트는 가상의 참고 경로로 유지; 개별 2-leg 전략의 신호, 체결/비용, 실거래 P&L 백테스트는 별도 개발 필요.

## 백테스트 (전체 바스켓 가정 참고)

    python basis_backtest.py data/basis_cash.jsonl --futures-csv data/snapshots_enhanced_YYYYMMDD.csv --output data/basis_report_new.json --evaluate-from YYYY-MM-DD --horizon 10 --cost-ticks COST --reserve-ticks RESERVE --min-edge-ticks EDGE

값은 평가기간 보기 전에 고정한다. JSONL의 계약별 현물/RP bundle과 기존 선물 CSV를 시간순 backward join. 또는 future 객체까지 포함한 동일 schema JSONL을 --futures-csv 없이 입력 가능. 최소 데이터 필드는 basis_engine.evaluate와 normalize의 FIELDS 참조.

신호 후 다음 관측에서 재검증해 1계약을 진입, 당시 산출한 개별 채권 델타 액면을 고정해 보유. 정해진 초 후 두 leg 청산 호가로 현금 P&L 계산, 잔량/대차 가능액 검증, 추가비용 공제. 위험 준비금은 진입 필터이지 실현 비용은 아님. 동일 현물 결제일의 intraday 거래만 지원(실제 intraday 회전 수수료/자금비용은 cost에 포함). 다일 carry 보유/만기 정산은 별도 실제 fixing 및 원리금·RP cashflow 원장 필요. 누락/잔량 부족/미청산은 unresolved, 해당 계약 신규 진입 차단; 보고서 closed_net_krw는 완료 거래만의 손익이며 전체 포트폴리오 수익 아님. 두 레그 동시 체결과 부분체결, 실제 latency, 현물 거래단위 라운딩, slippage, 마진/증거금·자금 한도, 불확실한 대차 회수 위험은 미구현.

검증: 합성 데이터와 기존 단위/안전 테스트. 실시간 CHECK 또는 역사적 바스켓·RP 원시데이터 없음; 실데이터 성과 보고는 아직 불가능. 사용자는 위 입력 규격의 실제 데이터 수집/내보내기가 필요하다.

### 만기보유 시나리오 (별도)

basis_settlement.py는 실제 공식 최종결제가격 및 결제일에 청산하는 각 현물채권의 실제 양방향 dirty/clean/yield 호가를 별도 입력받아 만기보유 시나리오를 계산한다. 입장 당시 계약별 델타 헤지액면을 유지하며, 결제일까지 고정 RP/헤어컷/대차 및 쿠폰 미래가치, 선물 진입가-공식 결제가, 명시된 총 추가비용과 증거금 자금비용을 합산한다. 공식 최종가격을 모델값으로 대체하지 않으며, 출처 및 검증 플래그가 필요하다. 수수료/담보 변동, 마진콜 및 실제 현금원장, 실제 레그 체결 여부는 미검증이므로 확정 실현손익이 아닌 시나리오다.

    python basis_settlement.py --entry ENTRY.json --final FINAL.json --direction short_future --cost-ticks COST --margin-cost-krw COST_KRW --output NEW.json

ENTRY는 future 포함 evaluate용 완전한 JSON 객체. FINAL은 contract, timestamp, cash_settlement_date, official_final_price, final_price_timestamp, official_source, official_verified(true), bonds(종목별 timestamp, firm, quote_kind, bid, ask, bid_face, ask_face) 포함. 공식 최종결제가와 실제 청산호가가 없는 경우 실행하지 않는다.
