# 자동 지표물 롤오버 (CHECK/허가된 기관 데이터 피드)

## 목적
국고채 2Y/3Y/5Y/10Y 지표물 별칭을 한 번 매핑하고 매일/매초 종목 변경을 추적한다. 발행 예정일이나 최신 발행물이라는 추측만으로 지표물을 선정하지 않는다. CHECK 개별종목 정보(표준코드, 발행일, 만기, 표면금리 등): https://helpcheck.koscom.co.kr/KO/61a671fdaa992dc2 . 국고채 신규 발행 일정 참고: https://www.law.go.kr/LSW/admRulInfoP.do?admRulSeq=2100000274858&chrClsCd=010202&urlMode=admRulLsInfoP . 발행 일정은 확인 보조 자료이지 실제 지표종목 피드가 아님.

## 최초 1회
1. 기존 Excel workbook을 열고 `python basis_rtd_collector.py --init-benchmark-sheet`를 실행하여 **빈** BenchmarkRTD 시트를 생성한다 (기존 시트 덮어쓰기 없음). 또는 `--benchmark-template benchmark_rtd_template.csv` 출력 후 A1부터 붙여넣기.
2. 4개 tenor별 안정적인 공급자 지표 alias 및 공급자가 반환하는 실제 종목코드/ISIN/종목 상세정보를 RTD 또는 승인된 내부 API에서 연결한다. 가격/호가 데이터는 공급자가 반환한 개별 종목 식별자에 동적으로 연결해야 한다. 새 종목을 코드에 입력하지 않는다. 기존 Excel 추가RTD에 관측된 3Y/10Y 수익률 별칭(KTBS03*161, KTBS10*161)은 수익률 필드 15175용이며 주문 가능 호가나 실제 ISIN을 확인하는 필드로 간주하지 않는다. **미확인 RTD 필드 ID/별칭을 생성하지 않았다.**
3. 각 행의 필드 정의:
   - tenor: 고정 2y,3y,5y,10y.
   - bond_code/isin/name/coupon_pct/issue_date/maturity/effective_date: 원천에서 실제 지표물 지정과 개별 종목 정보를 읽는다. 표면금리 % 숫자, 날짜 ISO YYYY-MM-DD, name은 국고03625-2912 같은 정규 종목명.
   - reference_timestamp: 원천에서 지표 별칭이 해당 종목으로 해석된 검증 시각 (ISO timezone 또는 Excel KST datetime, 5분 이내). 단순 NOW()로 갱신 금지. reference_timestamp는 실제 공급자 응답 시각이어야 함.
   - source: 데이터 공급자 또는 승인된 내부 피드 식별자. 시스템이 이 문자열 자체를 인증한 것은 아니다.
   - quote_isin: **호가 응답이 반환한 실제 종목 ISIN**. reference ISIN 셀을 단순 복제하지 않는다.
   - 나머지 필드는 BasisRTD와 동일. spot_settlement, timestamp, quote_kind, bid, ask, firm 필요; RP 및 잔량/대차값은 해당 기능에만 필요. quote source timestamp는 3초 이내. 호가/수익률 단위는 기존 규격.
4. 현물_BPV_시작.bat 실행. 자동 모드가 기본 launcher이며 command line은 `python basis_rtd_collector.py --auto-benchmarks`. 기존 BasisRTD는 비지표 결제 바스켓을 계속 수집할 때 사용. 지표물은 한 행을 각 활성 계약에 자동 연결하여 수작업 중복 행을 제거한다. 현재 계약월과 결제 바스켓 마스터는 여전히 별도 관리 대상이며 KRX 신규 계약 등록 자동화는 후속 과제.

## 실행 상태
- 원천 지표 참조와 quote_isin 일치, 4개 tenor 중복/누락, ISIN checksum, 발행/만기/표면금리/원래 연물, 알려진 기존 종목정보 충돌을 검증.
- 동일 매핑 두 번 연속 관측 후 변경 승인. 신규 매핑 발행일이 이전보다 오래된 경우 또는 식별자가 불일치하면 블록. 신규 버전 발효 시각보다 앞선 호가를 버리고, 새 버전의 최신 firm 호가가 수집될 때까지 헤지 계산 미판정.
- 상태 파일 `data/benchmark_status.json`은 atomic replace. 버전 변경만 `data/benchmark_versions/<hash>.json`에 관측 시각과 각 종목 정보를 보존. `basis_hedge_cash.jsonl`에 버전 ID 기록. 원천 변경/오류 시 기존 지표 별칭은 제거(명시적 바스켓 분석은 별도). 상태 6초 이상 미갱신 또는 초기 파일 없음이면 자동 지표 차단. 수동 static master는 연구용으로만 유지.
- 대시보드 종목 선택란에 2y/3y/5y/10y 입력(기본 3y). 자동 신규 지표물에 따라 BPV, 계약수, curve-risk 재계산. 변경 전후에 수동 티켓 확인한 코드/수량/버전이 달라지면 생성 중단 후 재확인. 자동 전송/기존 보유 포지션 자동 청산·롤오버 없음.
- 기존 과거 바스켓 replay는 정적 master 유지. 새 지표물 로그에는 당시 버전 연결 정보가 있지만 독립 지표 전략 과거 재생은 해당 버전 파일 as-of 연동 연구 추가 필요. 버전 수집 이후만 자동 지표물 기록이며 과거에 새 종목을 소급 적용하지 않는다.

실제 CHECK RTD 신규 alias 및 필드 매핑은 현장 사용자가 승인된 데이터에서 연결해야 한다. 일반 웹 페이지/공공 발행 정보는 검증 참고용이며 승인된 금융시장 데이터 소스 및 라이선스 없이 직접 재배포/거래를 자동화하지 않는다. 테스트는 합성 소스 기반이며 실시간 PC에서 검증되지 않았다.
