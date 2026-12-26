"""K+CHARGER 애드온 상수 및 유틸리티.

서버 부하 방지 규칙(사용자 및 AI 에이전트/봇 공통 준수):
- 기본 자동 조회 주기: 300분(5시간) 이상 권장
- 충전소 순차 조회 지연: 최소 3초 + 0~1.2초 랜덤 지터
- 수동 갱신 쿨다운: 최소 30초
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ADDON_NAME = "K+CHARGER 전기차 충전소"
ADDON_VERSION = "1.1.5"

BASE_URL = "https://kcharger.net/App2"
BASE_PAGE_URL = f"{BASE_URL}/base.php"
SEARCH_API_URL = f"{BASE_URL}/Search.php"
STATION_API_URL = f"{BASE_URL}/Station.php"

DEFAULT_SYNC_INTERVAL_MINUTES = 300  # 5시간 (서버 부하 방지 기본값)
DEFAULT_CHARGING_SYNC_INTERVAL_MINUTES = 60  # 충전중일 때 1시간 주기
DEFAULT_REQUEST_DELAY_SECONDS = 3
DEFAULT_MANUAL_COOLDOWN_SECONDS = 30
DEFAULT_MQTT_TOPIC_PREFIX = "kcharger"

REQUEST_TIMEOUT_SECONDS = 20
REQUEST_JITTER_MAX_SECONDS = 1.2

USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 13; SM-S918N) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)

try:
    KST = ZoneInfo("Asia/Seoul")
except ZoneInfoNotFoundError:
    KST = timezone(timedelta(hours=9))


def now_kst() -> datetime:
    return datetime.now(KST)


def now_kst_str() -> str:
    return now_kst().strftime("%Y-%m-%d %H:%M:%S")
