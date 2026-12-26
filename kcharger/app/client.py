"""K+CHARGER (https://kcharger.net/App2) 비동기 HTTP 클라이언트.

주의(서버 부하 방지):
- 모든 충전소·이용내역 조회는 병렬이 아닌 순차 호출로 수행하며,
  요청 간 request_delay_seconds(기본 3초) + 0~1.2초 랜덤 지터를 강제한다.
- 본 모듈은 비공식 개인용 연동 도구이며 사용에 따른 책임은 사용자 본인에게 있다.
"""

from __future__ import annotations

import asyncio
import calendar
import json
import logging
import random
import re
from typing import Any
from urllib.parse import urljoin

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
MAIN_API_URL = f"{BASE_URL}/Main.php"


def _parse_json_safe(text: str) -> Any:
    raw = (text or "").strip()
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _parse_number(val: Any) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    s = re.sub(r"[^\d.\-]", "", str(val or ""))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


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
    if str(status_code) == "1":
        return "available"
    if str(status_code) == "2":
        return "charging"
    return "other"


def _extract_station_dicts_recursive(obj: Any, out: list[dict[str, Any]], seen: set[str]) -> None:
    """JSON 응답 내 어디에 있든 SID/KEY를 가진 충전소 dict를 모두 추출한다."""
    if isinstance(obj, dict):
        sid = str(obj.get("SID") or obj.get("sid") or obj.get("STATION_SID") or "").strip()
        name = str(obj.get("NAME") or obj.get("name") or obj.get("STATION_NAME") or "").strip()
        if sid and name and sid not in seen and not obj.get("ChargerNo"):
            seen.add(sid)
            out.append(
                {
                    "sid": sid,
                    "name": name,
                    "address": f"{obj.get('ADD1', '')} {obj.get('ADD2', '')}".strip(),
                    "speed": str(obj.get("speed") or ""),
                    "connector": str(obj.get("connector") or ""),
                    "source": "account_favorite",
                }
            )
            return
        for v in obj.values():
            _extract_station_dicts_recursive(v, out, seen)
    elif isinstance(obj, list):
        for item in obj:
            _extract_station_dicts_recursive(item, out, seen)


def _find_ajax_calls(html: str) -> list[tuple[str, str]]:
    """HTML 내부 AjaxSendData({ command: '...' }, 'url') 호출 목록을 추출한다."""
    calls: list[tuple[str, str]] = []
    # 패턴 1: AjaxSendData({ command:"Search", ... }, "/App2/Foo.php", ...)
    for m in re.finditer(
        r"AjaxSendData\s*\(\s*\{[^}]*command\s*:\s*['\"]([^'\"]+)['\"][^}]*\}\s*,\s*['\"]([^'\"]*)['\"]",
        html,
        re.S,
    ):
        cmd = m.group(1).strip()
        url = m.group(2).strip()
        if cmd.lower() == "logout":
            continue
        calls.append((cmd, url))
    return calls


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
        self._main_html_cache: str = ""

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
                return True, "회원 로그인"
            _LOGGER.warning("K+CHARGER 회원 로그인 실패(응답: %s) -> 비회원 모드로 폴백", txt[:120])

        async with self._session.post(BASE_PAGE_URL, data={"command": "NonMember"}) as resp:
            await resp.text()
        self.logged_in_member = False
        return False, "비회원 세션"

    async def _get_main_html(self) -> str:
        assert self._session is not None
        if not self._main_html_cache:
            await self._throttle()
            async with self._session.get(BASE_PAGE_URL) as resp:
                self._main_html_cache = await resp.text()
        return self._main_html_cache

    def _find_menu_param(self, html: str, keywords: tuple[str, ...]) -> str:
        soup = BeautifulSoup(html, "html.parser")
        for el in soup.find_all(["button", "div", "a", "li"]):
            txt = el.get_text(" ", strip=True)
            if any(kw in txt for kw in keywords):
                onclick = str(el.get("onclick") or "")
                href = str(el.get("href") or "")
                m = re.search(r"base\.php\?p=([A-Za-z0-9_]+)", onclick + " " + href)
                if m:
                    return m.group(1)
        for kw in keywords:
            m = re.search(rf"base\.php\?p=([A-Za-z0-9_]+)[^<]{{0,200}}{re.escape(kw)}", html)
            if m:
                return m.group(1)
        return ""

    async def fetch_account_summary(self) -> dict[str, Any]:
        """Main.php(command=GetFirst)에서 보유캐시 및 진행중인 충전 여부를 조회한다."""
        assert self._session is not None
        if not self.logged_in_member:
            return {"cash": None, "charging": False}

        await self._throttle()
        async with self._session.post(MAIN_API_URL, data={"command": "GetFirst"}) as resp:
            txt = await resp.text()
        data = _parse_json_safe(txt)
        if not isinstance(data, dict):
            _LOGGER.warning("GetFirst 응답 파싱 실패: %s", txt[:160])
            return {"cash": None, "charging": False}

        cash_raw = data.get("cash")
        cash_val = int(_parse_number(cash_raw)) if cash_raw is not None and str(cash_raw) != "" else None
        charging_val = bool(data.get("charging"))
        _LOGGER.info("계정 요약 조회 완료: 보유캐시=%s원, 충전중=%s", cash_val, charging_val)
        return {
            "cash": cash_val,
            "charging": charging_val,
            "raw_keys": list(data.keys()),
        }

    async def fetch_account_favorites(self) -> list[dict[str, Any]]:
        """로그인된 계정의 '단골 충전소(자주 이용하는 충전소)' 목록을 가져온다."""
        assert self._session is not None
        if not self.logged_in_member:
            return []

        main_html = await self._get_main_html()
        fav_page_param = self._find_menu_param(main_html, ("단골", "즐겨"))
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

        # 방식 1: 페이지 내 모든 AjaxSendData 호출 자동 감지 (상대/절대 경로 모두 지원)
        m_pname = re.search(r"var\s+pageName\s*=\s*['\"]([^'\"]+)['\"]", fav_html)
        pname = m_pname.group(1) if m_pname else fav_page_param
        ajax_calls = _find_ajax_calls(fav_html)
        if not ajax_calls:
            # 폴백 후보
            ajax_calls = [("Search", f"/App2/{fav_page_param.capitalize()}.php")]

        for cmd, rel_url in ajax_calls:
            api_url = urljoin(f"{BASE_URL}/", rel_url) if rel_url else fav_url
            await self._throttle()
            form = {
                "command": cmd,
                f"saveSearch[{pname}][schPage]": "List",
            }
            async with self._session.post(api_url, data=form) as resp:
                api_txt = await resp.text()
            data = _parse_json_safe(api_txt)
            if data is not None:
                _LOGGER.info(
                    "단골 충전소 API 응답(%s, cmd=%s): type=%s keys=%s",
                    api_url,
                    cmd,
                    type(data).__name__,
                    list(data.keys()) if isinstance(data, dict) else len(data),
                )
                _extract_station_dicts_recursive(data, stations, seen_sids)
            else:
                _LOGGER.info("단골 충전소 API 비JSON 응답(%s, cmd=%s): %s", api_url, cmd, api_txt[:180])
                for m in re.finditer(r"base\.php\?p=station&(?:amp;)?KEY=(\d+)", api_txt):
                    sid = m.group(1)
                    if sid not in seen_sids:
                        seen_sids.add(sid)
                        stations.append({"sid": sid, "name": f"충전소 {sid}", "address": "", "source": "account_favorite"})
            if stations:
                break

        # 방식 2: HTML 원문에 직접 렌더링된 station 링크 파싱
        if not stations:
            for m in re.finditer(r"base\.php\?p=station&(?:amp;)?KEY=(\d+)", fav_html):
                sid = m.group(1)
                if sid not in seen_sids:
                    seen_sids.add(sid)
                    stations.append({"sid": sid, "name": f"충전소 {sid}", "address": "", "source": "account_favorite"})

        if not stations:
            _LOGGER.warning("단골 충전소 페이지(%s)에서 충전소를 찾지 못함. 감지된 Ajax=%s", fav_page_param, ajax_calls)
        else:
            _LOGGER.info("계정 단골 충전소 %d곳 감지: %s", len(stations), [s["name"] for s in stations])
        return stations

    async def fetch_usage_history_month(self, year: int, month: int) -> list[dict[str, Any]]:
        """로그인된 계정의 특정 월(YYYY-MM) 이용내역을 조회해 표준 리스트로 반환한다."""
        assert self._session is not None
        if not self.logged_in_member:
            return []

        main_html = await self._get_main_html()
        hist_param = self._find_menu_param(main_html, ("이용내역", "충전내역"))
        if not hist_param:
            _LOGGER.warning("메인 메뉴에서 이용내역 페이지 링크를 찾지 못했습니다.")
            return []

        last_day = calendar.monthrange(year, month)[1]
        start_str = f"{year:04d}-{month:02d}-01"
        end_str = f"{year:04d}-{month:02d}-{last_day:02d}"

        await self._throttle()
        hist_url = f"{BASE_PAGE_URL}?p={hist_param}"
        async with self._session.get(hist_url) as resp:
            hist_html = await resp.text()

        m_pname = re.search(r"var\s+pageName\s*=\s*['\"]([^'\"]+)['\"]", hist_html)
        pname = m_pname.group(1) if m_pname else hist_param

        # 페이지 내 날짜 input id 자동 감지
        soup = BeautifulSoup(hist_html, "html.parser")
        date_ids = [
            str(inp.get("id"))
            for inp in soup.find_all("input")
            if inp.get("id") and (
                str(inp.get("type") or "").lower() == "date"
                or "date" in str(inp.get("id")).lower()
                or "start" in str(inp.get("id")).lower()
                or "end" in str(inp.get("id")).lower()
                or "sday" in str(inp.get("id")).lower()
                or "eday" in str(inp.get("id")).lower()
            )
        ]
        start_id = date_ids[0] if len(date_ids) >= 1 else "schStartDate"
        end_id = date_ids[1] if len(date_ids) >= 2 else "schEndDate"

        ajax_calls = _find_ajax_calls(hist_html)
        if not ajax_calls:
            ajax_calls = [("Search", f"/App2/{hist_param.capitalize()}.php")]

        cmd, rel_url = ajax_calls[0]
        api_url = urljoin(f"{BASE_URL}/", rel_url) if rel_url else hist_url
        _LOGGER.info(
            "이용내역 조회(%04d-%02d): page=%s api=%s cmd=%s inputs=(%s,%s)",
            year, month, hist_param, api_url, cmd, start_id, end_id,
        )

        await self._throttle()
        form = {
            "command": cmd,
            f"saveSearch[{pname}][schPage]": "1",
            f"saveSearch[{pname}][{start_id}]": start_str,
            f"saveSearch[{pname}][{end_id}]": end_str,
            start_id: start_str,
            end_id: end_str,
        }
        async with self._session.post(api_url, data=form) as resp:
            api_txt = await resp.text()

        data = _parse_json_safe(api_txt)
        if not isinstance(data, (dict, list)):
            _LOGGER.warning("이용내역 API 비JSON 응답(%04d-%02d): %s", year, month, api_txt[:220])
            return []

        raw_rows: list[dict[str, Any]] = []
        if isinstance(data, list):
            raw_rows = [r for r in data if isinstance(r, dict)]
        else:
            for k in ("rows", "list", "data", "history", "items"):
                if isinstance(data.get(k), list):
                    raw_rows = [r for r in data[k] if isinstance(r, dict)]
                    break
            if not raw_rows:
                # 딕셔너리 안에 첫 리스트 탐색
                for v in data.values():
                    if isinstance(v, list) and v and isinstance(v[0], dict):
                        raw_rows = v
                        break

        if raw_rows:
            _LOGGER.info("이용내역(%04d-%02d) %d건 수신 (샘플 키: %s)", year, month, len(raw_rows), list(raw_rows[0].keys())[:15])
        else:
            _LOGGER.info("이용내역(%04d-%02d) 0건 (응답 키: %s)", year, month, list(data.keys()) if isinstance(data, dict) else [])

        records: list[dict[str, Any]] = []
        from datetime import datetime
        from .const import KST

        def _fmt_ts(raw_val: Any) -> tuple[str, int | None]:
            s = str(raw_val or "").strip()
            if not s:
                return "", None
            if s.isdigit() and len(s) >= 9:
                ts = int(s[:10])
                return datetime.fromtimestamp(ts, tz=KST).strftime("%Y-%m-%d %H:%M"), ts
            return s, None

        for idx, r in enumerate(raw_rows):
            start_dt, ts1 = _fmt_ts(
                r.get("STIME") or r.get("START_TIME") or r.get("STARTTIME") or r.get("startTime")
                or r.get("SDATE") or r.get("START_DT") or r.get("CHG_START_DT") or r.get("start")
            )
            end_dt, ts2 = _fmt_ts(
                r.get("ETIME") or r.get("END_TIME") or r.get("ENDTIME") or r.get("endTime")
                or r.get("EDATE") or r.get("END_DT") or r.get("CHG_END_DT") or r.get("end")
            )
            duration = str(
                r.get("USE_TIME") or r.get("USETIME") or r.get("DURATION")
                or r.get("CHG_TIME") or r.get("duration") or ""
            ).strip()
            if not duration and ts1 is not None and ts2 is not None and ts2 >= ts1:
                secs = ts2 - ts1
                h, rem = divmod(secs, 3600)
                m_dur, s_dur = divmod(rem, 60)
                duration = f"{h}시간 {m_dur}분 {s_dur}초" if h else f"{m_dur}분 {s_dur}초"

            charger_no = str(
                r.get("NUMBER") or r.get("ChargerNo") or r.get("CHARGER_NO") or r.get("CHARGERNO")
                or r.get("CHGER_ID") or r.get("chargerNo") or ""
            ).strip()
            post_name = str(r.get("POSTNAME") or "").strip()
            ch_name = str(
                r.get("NAME") or r.get("STATION_NAME") or r.get("ST_NAME")
                or r.get("CHARGER_NAME") or r.get("stationName") or ""
            ).strip()
            station_name = f"{post_name} {ch_name}".strip() if post_name and ch_name not in post_name else (post_name or ch_name)

            # 충전량 (Wh 기준: UseList.php의 CHARGED 컬럼이 Wh 단위)
            wh_raw = (
                r.get("CHARGED") if r.get("CHARGED") is not None else
                r.get("WH") if r.get("WH") is not None else
                r.get("USE_WH") if r.get("USE_WH") is not None else
                r.get("CHARGE_WH") if r.get("CHARGE_WH") is not None else
                r.get("AMOUNT") if r.get("AMOUNT") is not None else
                r.get("POWER") if r.get("POWER") is not None else
                r.get("CHG_QTY") if r.get("CHG_QTY") is not None else
                r.get("KWH")
            )
            wh_val = _parse_number(wh_raw)
            if r.get("KWH") is not None and r.get("CHARGED") is None and r.get("WH") is None and wh_val < 500:
                wh_val = round(wh_val * 1000.0, 1)

            cost_raw = (
                r.get("PAYED") if r.get("PAYED") is not None else
                r.get("PRICE") if r.get("PRICE") is not None else
                r.get("PAY_PRICE") if r.get("PAY_PRICE") is not None else
                r.get("COST") if r.get("COST") is not None else
                r.get("AMT") if r.get("AMT") is not None else
                r.get("CHARGE_PRICE") if r.get("CHARGE_PRICE") is not None else
                r.get("TOTAL_PRICE")
            )
            cost_val = int(round(_parse_number(cost_raw)))

            pay_raw = str(
                r.get("PAYMETHOD") if r.get("PAYMETHOD") is not None else
                (r.get("PAY_TYPE") or r.get("PAYTYPE") or r.get("PAYMENT") or "")
            ).strip()
            pay_map = {"0": "캐시", "1": "신용카드", "2": "로밍", "C": "캐시"}
            pay_type = pay_map.get(pay_raw, pay_raw)

            rec_id = str(r.get("TRADE_NO") or r.get("SID") or r.get("SEQ") or f"{year:04d}{month:02d}_{idx}_{start_dt}_{charger_no}")
            records.append(
                {
                    "id": rec_id,
                    "month": f"{year:04d}-{month:02d}",
                    "start_time": start_dt,
                    "end_time": end_dt,
                    "duration": duration,
                    "charger_no": charger_no,
                    "station_name": station_name,
                    "wh": round(wh_val, 1),
                    "kwh": round(wh_val / 1000.0, 2),
                    "cost_won": cost_val,
                    "pay_type": pay_type,
                }
            )
        return records

    async def search_stations(self, keyword: str, limit: int = 30) -> list[dict[str, Any]]:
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
            conn_str = ", ".join(str(x) for x in contype if x) if isinstance(contype, list) else str(contype or "")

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
