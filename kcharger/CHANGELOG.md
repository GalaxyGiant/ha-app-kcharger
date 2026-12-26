# Changelog

## 1.0.0

- K+CHARGER(클린일렉스 `kcharger.net`) 단골 충전소 자동 연동 및 비회원 충전소 검색·즐겨찾기 관리
- 충전소별 실시간 충전기 상태 조회(사용가능/사용중/케이블미분리/점검중, 출력 kW, 커넥터, 충전기 번호)
- 서버 부하 방지 기본 정책 적용: 기본 자동 조회 주기 **300분(5시간)**, 순차 요청 간 **3초 + 랜덤 지터**, 수동 갱신 **30초 쿨다운**
- MQTT Discovery 센서(`total_available`, `any_available`, 충전소별 `available`) 및 수동 갱신 버튼(`button.kcharger_refresh`) 지원
- 모바일 HA 앱 친화적 Ingress 웹 UI (`panel_admin: false`, 상단바 자동 숨김, `🏠 홈으로` 복귀 버튼)
