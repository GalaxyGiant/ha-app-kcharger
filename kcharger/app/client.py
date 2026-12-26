"""K+CHARGER (https://kcharger.net/App2) 비동기 HTTP 클라이언트.

주의(서버 부하 방지):
- 모든 충전소 조회는 병렬이 아닌 순차 호출로 수행하며,
  요청 간 request_delay_seconds(기본 3초) + 0~1.2초 랜덤 지터를 강제한다.
- 본 모듈은 비공식 개인용 연동 도구이며 사용에 따른 책임은 사용자 본인에게 있다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import re
from typing import Any

import aiohttp
from bs4 import BeautifulSoup

from .const import (
    BASE_PAGE_URL,
    BASE_URL,
    REQUEST_JITTER_MAX_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    SEARCH_API_URL,
    STATION_API_URL,
    USER_AGENT,
)

_LOGGER = logging.getLogger(__name__)


def _parse_json_safe(text: str) -> Any:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def classify_charger_status(status_text: str, status_code: str = "") -> str:
    """충전기 상태 문자열을 표준 상태 키로 분류한다."""
    s = (status_text or "").strip()
    if "사용가능" in s or "대기" in s or "충전가능" in s:
        return "available"
    if "사용중" in s or "충전중" in s:
        return "charging"
    if "미분리" in s or "커넥터" in s:
        return "cable_connected"
    if "점검" in s or "고장" in s or "통신" in s or "미연결" in s or "중지" in s:
        return "offline"
    # StatusCode 폴백 (K-Charger 관제 코드: 1=사용가능, 2=사용중, 7=케이블미분리 등)
    if str(status_code) == "1":
        return "available"
    if str(status_code) == "2":
        return "charging"
    return "other"


class KChargerClient:
    """클린일렉스 K+CHARGER 웹앱 세션 클라이언트."""

    def __init__(
        self,
        username: str = "",
        password: str = "",
        request_delay_seconds: int = 3,
    ) -> None:
        self.username = (username or "").strip()
        self.password = password or ""
        self.request_delay_seconds = max(1, int(request_delay_seconds))
        self._session: aiohttp.ClientSession | None = None
        self.logged_in_member: bool = False
        self._last_request_ts: float = 0.0

    async def __aenter__(self) -> KChargerClient:
        timeout = aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
            "Referer": BASE_PAGE_URL,
        }
        jar = aiohttp.CookieJar(unsafe=True)
        self._session = aiohttp.ClientSession(timeout=timeout, headers=headers, cookie_jar=jar)
        return self

    async def __aexit__(self, *args: Any) -> None:
        if self._session:
            await self._session.close()
            self._session = None

    async def _throttle(self) -> None:
        """서버 부하 방지를 위해 요청 간 지연 시간 + 랜덤 지터를 적용한다."""
        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._last_request_ts > 0:
            target_gap = self.request_delay_seconds + random.uniform(0.0, REQUEST_JITTER_MAX_SECONDS)
            elapsed = now - self._last_request_ts
            if elapsed < target_gap:
                await asyncio.sleep(target_gap - elapsed)
        self._last_request_ts = loop.time()

    async def ensure_session(self) -> tuple[bool, str]:
        """회원 로그인(계정 설정 시) 또는 비회원 세션을 초기화한다."""
        assert self._session is not None
        # 초기 쿠키 발급
        async with self._session.get(BASE_PAGE_URL) as resp:
            await resp.text()

        if self.username and self.password:
            payload = {
                "command": "Login",
                "id": self.username,
                "pw": self.password,
                "autoCheck": "1",
                "appVer": "0",
                "sdkVer": "0",
            }
            async with self._session.post(BASE_PAGE_URL, data=payload) as resp:
                txt = (await resp.text()).strip()
            parsed = _parse_json_safe(txt)
            if isinstance(parsed, dict) and (parsed.get("uid") or parsed.get("ukey")):
                self.logged_in_member = True
                _LOGGER.info("K+CHARGER 회원 로그인 성공")
                return True, "회원 로그인 성공"
            _LOGGER.warning("K+CHARGER 회원 로그인 실패(응답: %s) -> 비회원 모드로 폴백", txt[:120])

        # 비회원 세션
        async with self._session.post(BASE_PAGE_URL, data={"command": "NonMember"}) as resp:
            await resp.text()
        self.logged_in_member = False
        return False, "비회원 세션 연결"

    async def fetch_account_favorites(self) -> list[dict[str, Any]]:
        """로그인된 계정의 '단골 충전소' 목록을 자동 탐색해 가져온다."""
        assert self._session is not None
        if not self.logged_in_member:
            return []

        await self._throttle()
        async with self._session.get(BASE_PAGE_URL) as resp:
            main_html = await resp.text()

        # 메인 화면에서 '단골' 또는 '즐겨' 메뉴의 base.php?p=... 경로 탐색
        fav_page_param = ""
        soup = BeautifulSoup(main_html, "html.parser")
        for el in soup.find_all(["button", "div", "a", "li"]):
            txt = el.get_text(" ", strip=True)
            if "단골" in txt or "즐겨" in txt:
                onclick = str(el.get("onclick") or "")
                href = str(el.get("href") or "")
                m = re.search(r"base\.php\?p=([A-Za-z0-9_]+)", onclick + " " + href)
                if m:
                    fav_page_param = m.group(1)
                    break

        if not fav_page_param:
            # HTML 원문에서 직접 정규식 폴백
            m = re.search(r"base\.php\?p=([A-Za-z0-9_]+)[^<]{0,200}(?:단골|즐겨)", main_html)
            if m:
                fav_page_param = m.group(1)

        if not fav_page_param:
            _LOGGER.warning("메인 메뉴에서 단골 충전소 페이지 링크를 찾지 못했습니다.")
            return []

        _LOGGER.info("단골 충전소 페이지 감지: base.php?p=%s", fav_page_param)
        await self._throttle()
        fav_url = f"{BASE_PAGE_URL}?p={fav_page_param}"
        async with self._session.get(fav_url) as resp:
            fav_html = await resp.text()

        stations: list[dict[str, Any]] = []
        seen_sids: set[str] = set()

        # 방식 1: 페이지 내부 AjaxSendData(..., "/App2/XXX.php") JSON API 호출
        m_api = re.search(r'AjaxSendData\s*\([^)]*command\s*:\s*["\']Search["\'][^)]*,\s*["\'](/App2/[^"\']+\.php)["\']', fav_html)
        m_pname = re.search(r'var\s+pageName\s*=\s*["\']([^"\']+)["\']', fav_html)
        if m_api:
            api_url = f"https://kcharger.net{m_api.group(1)}"
            pname = m_pname.group(1) if m_pname else fav_page_param
            await self._throttle()
            form = {
                "command": "Search",
                f"saveSearch[{pname}][schPage]": "List",
            }
            async with self._session.post(api_url, data=form) as resp:
                api_txt = await resp.text()
            data = _parse_json_safe(api_txt)
            rows = []
            if isinstance(data, dict):
                rows = data.get("rows") or data.get("list") or data.get("stations") or []
            elif isinstance(data, list):
                rows = data
            for r in rows:
                if not isinstance(r, dict):
                    continue
                sid = str(r.get("SID") or r.get("sid") or r.get("KEY") or "").strip()
                if not sid or sid in seen_sids:
                    continue
                seen_sids.add(sid)
                stations.append(
                    {
                        "sid": sid,
                        "name": str(r.get("NAME") or r.get("name") or f"충전소 {sid}").strip(),
                        "address": f"{r.get('ADD1', '')} {r.get('ADD2', '')}".strip(),
                        "speed": str(r.get("speed") or ""),
                        "connector": str(r.get("connector") or ""),
                        "source": "account_favorite",
                    }
                )

        # 방식 2: HTML에 직접 렌더링된 base.php?p=station&KEY=<SID> 링크 파싱
        if not stations:
            for m in re.finditer(r"base\.php\?p=station&(?:amp;)?KEY=(\d+)", fav_html):
                sid = m.group(1)
                if sid in seen_sids:
                    continue
                seen_sids.add(sid)
                stations.append(
                    {
                        "sid": sid,
                        "name": f"충전소 {sid}",
                        "address": "",
                        "speed": "",
                        "connector": "",
                        "source": "account_favorite",
                    }
                )

        _LOGGER.info("계정 단골 충전소 %d곳 감지", len(stations))
        return stations

    async def search_stations(self, keyword: str, limit: int = 30) -> list[dict[str, Any]]:
        """충전소명 또는 주소로 K+CHARGER 충전소를 검색한다."""
        assert self._session is not None
        kw = (keyword or "").strip()
        if not kw:
            return []

        await self._throttle()
        form = {
            "command": "Search",
            "saveSearch[search][schPage]": "List",
            "saveSearch[search][schName]": kw,
            "saveSearch[search][schAddr]": "",
            "saveSearch[search][schState]": "",
        }
        async with self._session.post(SEARCH_API_URL, data=form) as resp:
            txt = await resp.text()
        data = _parse_json_safe(txt)
        rows = data.get("rows", []) if isinstance(data, dict) else []

        results: list[dict[str, Any]] = []
        for r in rows[:limit]:
            if not isinstance(r, dict):
                continue
            sid = str(r.get("SID") or "").strip()
            if not sid:
                continue
            results.append(
                {
                    "sid": sid,
                    "name": str(r.get("NAME") or "").strip(),
                    "address": f"{r.get('ADD1', '')} {r.get('ADD2', '')}".strip(),
                    "speed": str(r.get("speed") or ""),
                    "connector": str(r.get("connector") or ""),
                    "total_count": int(r.get("allCount") or 0),
                    "available_count": int(r.get("canUse") or 0),
                    "message": str(r.get("message") or ""),
                }
            )
        return results

    async def fetch_station_detail(self, sid: str) -> dict[str, Any] | None:
        """단일 충전소(SID)의 상세 정보와 개별 충전기 실시간 상태를 조회한다."""
        assert self._session is not None
        sid_str = str(sid).strip()
        if not sid_str:
            return None

        await self._throttle()
        form = {
            "command": "Search",
            "saveSearch[station][KEY]": sid_str,
        }
        async with self._session.post(STATION_API_URL, data=form) as resp:
            txt = await resp.text()
        data = _parse_json_safe(txt)
        if not isinstance(data, dict) or not data.get("station"):
            _LOGGER.warning("충전소 상세 조회 실패 (SID=%s): %s", sid_str, txt[:120])
            return None

        st = data.get("station") or {}
        raw_chargers = data.get("chargers") or []
        chargers: list[dict[str, Any]] = []
        available_cnt = 0
        charging_cnt = 0
        cable_cnt = 0
        offline_cnt = 0

        for ch in raw_chargers:
            if not isinstance(ch, dict):
                continue
            status_text = str(ch.get("STATUS") or "").strip()
            status_code = str(ch.get("StatusCode") or "")
            category = classify_charger_status(status_text, status_code)
            if category == "available":
                available_cnt += 1
            elif category == "charging":
                charging_cnt += 1
            elif category == "cable_connected":
                cable_cnt += 1
            else:
                offline_cnt += 1

            contype = ch.get("CONTYPE")
            if isinstance(contype, list):
                conn_str = ", ".join(str(x) for x in contype if x)
            else:
                conn_str = str(contype or "")

            chargers.append(
                {
                    "charger_sid": str(ch.get("SID") or ""),
                    "charger_no": str(ch.get("ChargerNo") or ""),
                    "type": str(ch.get("TYPE") or ""),
                    "capacity_kw": str(ch.get("CAPA") or ""),
                    "connector": conn_str,
                    "status": status_text or "알수없음",
                    "status_category": category,
                    "color": str(ch.get("color") or ""),
                }
            )

        open_t = str(st.get("OPENTIME") or "00:00")
        close_t = str(st.get("CLOSETIME") or "00:00")
        operating_hours = "24시간" if (open_t == "00:00" and close_t == "00:00") else f"{open_t} ~ {close_t}"

        return {
            "sid": sid_str,
            "name": str(st.get("NAME") or f"충전소 {sid_str}").strip(),
            "address": f"{st.get('ADD1', '')} {st.get('ADD2', '')}".strip(),
            "use_type": str(st.get("USETYPE") or ""),
            "operating_hours": operating_hours,
            "parking": str(st.get("PARKING") or ""),
            "total_count": len(chargers),
            "available_count": available_cnt,
            "charging_count": charging_cnt,
            "cable_connected_count": cable_cnt,
            "offline_count": offline_cnt,
            "chargers": chargers,
        }
