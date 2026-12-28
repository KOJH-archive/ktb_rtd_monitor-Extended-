# KTB desk microstructure research (2026-12-26)

## 목적과 증거
국내 시장에 맞춘 연구용 모듈. 실제 특정 외국계 하우스의 비공개 주문 규칙은 확인할 수 없다. 아래는 공개 연구와 시장 구조에 근거한 검증 가능한 가설이고 수익을 보장하지 않는다.

- 한국은행 경제연구 2015-8: 외국인 국채선물 순매수의 예상 밖 성분이 현·선물의 가격 발견 과정에 기여. 일별 연구이므로 1초 예측으로 외삽하지 않는다. https://www.bok.or.kr/portal/bbs/P0002456/view.do?menuNo=500789&nttId=207794
- 한국은행 채권시장 강의: 외국인 선물 매매로 괴리가 생기면 국내 기관의 현선물 차익거래 유인이 발생. https://www.bok.or.kr/portal/bbs/P0000217/view.do?nttId=10047980&menuNo=200144
- 유안타 2025년 연구: 역외 선물·현물 포지션과 에셋스왑/선물환/본드포워드의 연결 가능성. https://www.myasset.com/myasset/research/rs_list/rs_view.cmd?SEQ=201128
- 2026년 7월 시장 분석: 외국인의 3년 매도·10년 매수가 플래트너와 부합할 가능성. https://kbthink.com/news-list/view.html?newsId=20260704074001994
- 2026년 12월 한화 연구 보도: 수급/외국인 선물의 영향력 확대. https://kbthink.com/news-list/view.html?newsId=20261221103918894
- Cont, Cucuringu, Zhang (2023), Cross-Impact of OFI: 다단계 흐름과 단기 시차 가설. https://www.maths.ox.ac.uk/node/65108
- Kolm, Westray (2026), Bayesian multilevel/cross-sectional OFI: 주식시장의 다단계 주문흐름 설명력 연구. https://doi.org/10.1007/s10479-026-07309-4
- KRX: 3Y/10Y 모두 액면 1억원, 0.01pt=1만원, 현금결제. 결제기준채권의 선도수익률을 이용해 가상 표준채권 이론가 산출. https://global.krx.co.kr/contents/GLB/02/0201/0201040501/GLB0201040501.jsp / https://global.krx.co.kr/contents/GLB/02/0201/0201040503/GLB0201040503.jsp / https://main.krxverse.co.kr/krx-academy/derivative/easytoknow

## 전략 가설과 분류
1. 외국인 주문흐름 충격: 누적 매수/매도의 차분에서 최근 60초 평균을 차감, 과거 표준편차로 표준화. 1~5단계 OFI 및 동종/타 만기 OFI와 함께 비교한다. 가격이 추종하거나 반대로 흡수되는 경우를 구분하는 연구는 후속. 공급자 누적량은 참가자별 체결 원장, 체결시각 또는 포지션이 아니다.
2. 3Y/10Y 커브: DV01 기준 수급의 합/차, 방향이 반대인 경우의 플래트너/스티프너 가설. 정수 계약 패키지의 잔여 DV01을 보고한다. 위험 중립이 아닌 1차 평행금리 충격 완화다.
3. 현선물: 실제 매수/매도 가능한 결제 바스켓과 RP/대차/쿠폰/경과이자/헤지·청산 비용을 입력해야 한다. 선물 매도 bid - 헤지 매수 환산 상단 - 비용 - 스트레스 준비금, 역방향은 헤지 매도 환산 하단 - 선물 매수 ask - 비용 - 준비금. basis_screen은 외부에서 계산된 환산값만 받아 후보를 판별한다. 단일 현물 지표금리/수동 적정가로는 검증된 무위험 거래가 아니다. 미국 CTD 인도 방식과 다르다.
4. 글로벌 전달: US Treasury futures, USD/KRW, KRW IRS, FX swap, 한국은행 이벤트 및 국고채 입찰. 동일 시각 관측과 데이터 지연 감사 후 독립적인 입력으로 확장한다. 미연결 상태에서는 추정하지 않는다.
5. 롤오버: 결제월별 호가/미결제약정, 캘린더 스프레드, 실제 롤 비용 필요. 현재 연속 심볼만으로 구현하지 않는다.

## 실행
기존 수집기를 변경하지 않는다. 250ms 수집 중 중복 호가 5초 heartbeat는 1초 연구에 충분하지 않다. 기존 수집기를 중지한 뒤, Excel RTD를 열어놓고 하나의 수집기만 실행한다.

    .\.venv32\Scripts\python.exe ktb_rtd_monitor.py --interval-ms 250 --log-all --log both --output-dir data --quiet

기존 로거의 호가/수급 CSV를 사용한다. 1초 버킷의 마지막 관측만 사용하고, 완료되지 않은 마지막 버킷은 버린다. 빈 초는 보간하지 않으며 날짜/갭/불량 호가에 윈도 리셋. 수집 호가가 동결된 경우는 원천 시각 없이 확인할 수 없다. 실제 주문 건수는 현재 수집코드에 연결되어 있지 않아 NA; 추후 bid/ask1~5_count 열 연결 시 계산한다.

    python desk_microstructure.py data/snapshots_enhanced_YYYYMMDD.csv --output data/desk_features_new.csv

평가 시작일과 비용은 사전에 지정한다. 다음은 사용자가 사전에 정한 날짜/추가비용(포인트)/계약별 DV01을 입력하는 예시 구조. DV01 생략 가능(커브 재생은 미실시). 데이터와 임계값의 사전 독립 선택은 운영자가 책임진다. 임계값 기본 OBI/OFI 0.1, foreign surprise z 2.0은 검증되지 않은 연구 초기값이다.

    python desk_microstructure.py INPUT.csv --output NEW.csv --evaluate-from YYYY-MM-DD --cost-points COST --dv01-3y D3 --dv01-10y D10

순차 비교: 1호가 OBI / 5호가 OBI / 자기 OFI / 상대 만기 OFI / 합산 OFI / 외국인 surprise. 1·5·10·30·60초 보유기간. 신호 완료 후 다음 관측의 반대호가로 진입, 종료 관측 반대호가 청산, touch 수량 최소 검사와 추가비용 반영. 포지션 중복 금지, 갭 넘는 거래 배제(실전 갭 위험은 미반영). 독립적인 전략 후보를 동시에 평가하지, 준최적 조합을 자동 선택하지 않는다. 동일 기간 결과를 보고 전략을 고르는 경우 별도 미사용 검증기간 필수. 실체결·부분체결·두 레그 동시 체결·시장충격·latency·margin·자금 조달·환헤지 비용은 미구현. 실전 무위험 수익을 입증하지 않는다.

## 후속 단계
- 원천 timestamp/실제 계약월/수급 갱신 주기/주문 건수 검증; 계약월 변경 때 세그먼트 명시.
- KRX 최종결제기준채권·실행 가능한 현물 호가와 RP/대차 입력을 연결해 선도수익률과 바스켓 환산 범위 계산.
- 기간별 사전 학습/검증/테스트 및 purge, 이벤트별·시간대별 분리, 부트스트랩 신뢰구간. 단순 OFI와 교차 OFI 대비 Bayesian/Ridge 모델의 증분 성능 확인 후 ML 도입.
- GUI 실시간 탭 및 기존 RV 신호와의 결합은 검증 후. 기본 main 및 자동매매에는 변화 없음.
- 모듈 및 단위 테스트는 Python 표준 라이브러리만 사용.
