# Changelog

## 1.1.4

- **충전중 단축 조회 주기(`charging_sync_interval_minutes`, 기본 60분/1시간)** 추가: `진행중인 충전`이 감지되면 자동으로 1시간마다 조회하고, 충전이 종료되면 기본 주기(300분)로 자동 복귀 (수동/자동 조회 중 충전 상태가 바뀌면 대기 중인 스케줄러도 즉시 재계산)

## 1.1.3

- 월 선택(`input[type=month]`) 변경 시 및 **`📅 이 달 조회`** 완료 시 선택한 월의 상세 이용내역이 초기화되지 않고 즉시 표시되도록 수정
- 월별 막대 그래프에 상단 **`kWh`**, 하단 **`금액 (횟수)`** (예: `43,019원 (3회)`)를 한눈에 함께 표시하도록 개선

## 1.1.2

- 이용내역의 Unix 타임스탬프(`STIME`, `ETIME`)를 KST 날짜·시각(`YYYY-MM-DD HH:MM`) 및 충전 소요시간(`X시간 Y분 Z초`)으로 깔끔하게 변환 표시

## 1.1.1

- `UseList.php` 실제 응답 컬럼(`TRADE_NO`, `STIME`, `ETIME`, `CHARGED`, `PAYED`, `PAYMETHOD`, `NUMBER`, `POSTNAME`, `NAME`)에 맞춰 이용내역 충전량(Wh)·금액(원)·충전시간·충전기번호 파싱 정확도 수정

## 1.1.0

- **단골 충전소(`base.php?p=favorit`) 파싱 보강**: 상대/절대 Ajax 경로 자동 감지 및 JSON 재귀 탐색으로 계정의 `자주 이용하는 충전소` 목록을 정확히 수집
- **계정 상태 연동 (`Main.php` `GetFirst`)**:
  - **보유캐시** (`sensor.kcharger_cash`, 원) 및 **진행중인 충전 여부** (`binary_sensor.kcharger_charging`, `ON`/`OFF`) MQTT 센서 및 웹 UI 배너 추가
- **이용내역 월별 조회 및 월별 집계 그래프 추가**:
  - 월 선택 조회 및 최근 6개월 순차 수집(요청 간 3초+지터 준수)
  - 월별 충전량(`Wh` / `kWh`) 및 금액(`원`) 전환 막대 그래프, 월별 집계표, 상세 이용내역 테이블 제공
  - `sensor.kcharger_monthly_wh`, `sensor.kcharger_monthly_cost` MQTT 센서 추가

## 1.0.0

- K+CHARGER(클린일렉스 `kcharger.net`) 단골 충전소 자동 연동 및 비회원 충전소 검색·즐겨찾기 관리
- 충전소별 실시간 충전기 상태 조회(사용가능/사용중/케이블미분리/점검중, 출력 kW, 커넥터, 충전기 번호)
- 서버 부하 방지 기본 정책 적용: 기본 자동 조회 주기 **300분(5시간)**, 순차 요청 간 **3초 + 랜덤 지터**, 수동 갱신 **30초 쿨다운**
- MQTT Discovery 센서(`total_available`, `any_available`, 충전소별 `available`) 및 수동 갱신 버튼(`button.kcharger_refresh`) 지원
- 모바일 HA 앱 친화적 Ingress 웹 UI (`panel_admin: false`, 상단바 자동 숨김, `🏠 홈으로` 복귀 버튼)
