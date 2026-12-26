"""K+CHARGER 전기차 충전소 모니터링 HA 애드온 메인 진입점 및 스케줄러."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from .client import KChargerClient
from .const import (
    ADDON_VERSION,
    DEFAULT_CHARGING_SYNC_INTERVAL_MINUTES,
    DEFAULT_MANUAL_COOLDOWN_SECONDS,
    DEFAULT_MQTT_TOPIC_PREFIX,
    DEFAULT_REQUEST_DELAY_SECONDS,
    DEFAULT_SYNC_INTERVAL_MINUTES,
    KST,
    now_kst,
)
from .mqtt_bridge import MqttBridge
from .storage import KChargerStorage
from .web import create_web_app

_LOGGER = logging.getLogger("kcharger")
OPTIONS_PATH = Path("/data/options.json")
STATE_PATH = Path("/data/state.json")
CACHE_PATH = Path("/data/cache.json")
HISTORY_PATH = Path("/data/history.json")


class MemoryLogHandler(logging.Handler):
    def __init__(self, max_entries: int = 250) -> None:
        super().__init__()
        self._buffer: deque[dict[str, str]] = deque(maxlen=max_entries)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._buffer.append(
                {
                    "time": datetime.fromtimestamp(record.created, tz=KST).strftime(
                        "%Y-%m-%d %H:%M:%S"
                    ),
                    "level": record.levelname,
                    "message": self.format(record),
                }
            )
        except Exception:
            pass

    def get_logs(self) -> list[dict[str, str]]:
        return list(self._buffer)


def _load_options() -> dict[str, Any]:
    if OPTIONS_PATH.exists():
        return json.loads(OPTIONS_PATH.read_text(encoding="utf-8"))
    return {}


async def _discover_supervisor_mqtt() -> dict[str, Any]:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return {}
    url = "http://supervisor/services/mqtt"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        timeout = aiohttp.ClientTimeout(total=10)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url, headers=headers) as resp:
                if resp.status == 200:
                    data = (await resp.json()).get("data") or {}
                    _LOGGER.info(
                        "Supervisor MQTT 자동 감지: %s:%s", data.get("host"), data.get("port")
                    )
                    return data
    except Exception as err:
        _LOGGER.warning("Supervisor MQTT 자동 감지 실패: %s", err)
    return {}


class KChargerAddonService:
    def __init__(self, options: dict[str, Any], log_handler: MemoryLogHandler) -> None:
        self.options = options
        self.log_handler = log_handler
        self.storage = KChargerStorage(STATE_PATH, CACHE_PATH, HISTORY_PATH)

        self.username = str(options.get("username") or "").strip()
        self.password = str(options.get("password") or "")
        self.sync_interval_minutes = int(
            options.get("sync_interval_minutes", DEFAULT_SYNC_INTERVAL_MINUTES)
        )
        self.charging_sync_interval_minutes = max(
            30,
            int(
                options.get(
                    "charging_sync_interval_minutes",
                    DEFAULT_CHARGING_SYNC_INTERVAL_MINUTES,
                )
            ),
        )
        self.request_delay_seconds = max(
            1, int(options.get("request_delay_seconds", DEFAULT_REQUEST_DELAY_SECONDS))
        )
        self.manual_cooldown_seconds = max(
            10, int(options.get("manual_cooldown_seconds", DEFAULT_MANUAL_COOLDOWN_SECONDS))
        )

        self.mqtt: MqttBridge | None = None
        self.sync_in_progress = False
        self.sync_status_text = "대기 중"
        self.next_sync_kst = ""
        self.last_error = ""
        self._last_manual_sync_ts = 0.0
        self._sync_lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._reschedule_event = asyncio.Event()

    def remaining_cooldown(self) -> int:
        if self._last_manual_sync_ts <= 0:
            return 0
        rem = int(self.manual_cooldown_seconds - (time.monotonic() - self._last_manual_sync_ts))
        return max(0, rem)

    def handle_mqtt_refresh(self) -> None:
        if self.sync_in_progress:
            _LOGGER.info("이미 조회가 진행 중이어서 MQTT 갱신 요청을 건너뜁니다.")
            return
        rem = self.remaining_cooldown()
        if rem > 0:
            _LOGGER.info("수동 갱신 쿨다운(%d초 남음)으로 MQTT 요청을 건너뜁니다.", rem)
            return
        asyncio.create_task(self.run_sync(manual=True))

    async def run_sync(self, manual: bool = False, include_current_month_history: bool = True) -> dict[str, Any]:
        if self._sync_lock.locked():
            return {"ok": False, "error": "이미 조회가 진행 중입니다."}
        if manual:
            rem = self.remaining_cooldown()
            if rem > 0:
                return {
                    "ok": False,
                    "error": f"서버 보호를 위해 {rem}초 후에 다시 시도하세요.",
                    "cooldown_remaining": rem,
                }

        async with self._sync_lock:
            self.sync_in_progress = True
            self.last_error = ""
            if manual:
                self._last_manual_sync_ts = time.monotonic()
            self.sync_status_text = "K+CHARGER 세션 연결 중..."
            try:
                async with KChargerClient(
                    username=self.username,
                    password=self.password,
                    request_delay_seconds=self.request_delay_seconds,
                ) as client:
                    is_member, mode_text = await client.ensure_session()

                    cash_val: int | None = None
                    charging_val = False
                    if is_member:
                        self.sync_status_text = "보유캐시·진행중 충전 확인 중..."
                        acc_info = await client.fetch_account_summary()
                        cash_val = acc_info.get("cash")
                        charging_val = bool(acc_info.get("charging", False))

                    target_map: dict[str, dict[str, str]] = {}
                    if is_member:
                        self.sync_status_text = "계정 단골 충전소 목록 확인 중..."
                        acc_favs = await client.fetch_account_favorites()
                        for f in acc_favs:
                            sid = str(f["sid"])
                            target_map[sid] = {
                                "sid": sid,
                                "name": f.get("name", ""),
                                "source": "account_favorite",
                            }

                    for mf in self.storage.get_manual_favorites():
                        sid = str(mf["sid"])
                        if sid not in target_map:
                            target_map[sid] = {
                                "sid": sid,
                                "name": mf.get("name", ""),
                                "source": "manual",
                            }

                    stations: list[dict[str, Any]] = []
                    total_n = len(target_map)
                    for idx, (sid, meta) in enumerate(target_map.items(), start=1):
                        if self._stop_event.is_set():
                            break
                        self.sync_status_text = f"충전소 조회 중 ({idx}/{total_n}): {meta.get('name') or sid}"
                        detail = await client.fetch_station_detail(sid)
                        if detail:
                            detail["source"] = meta["source"]
                            stations.append(detail)

                    # 당월 이용내역도 함께 갱신 (회원 로그인 시)
                    if is_member and include_current_month_history:
                        cur = now_kst()
                        ym = cur.strftime("%Y-%m")
                        self.sync_status_text = f"당월({ym}) 이용내역 확인 중..."
                        recs = await client.fetch_usage_history_month(cur.year, cur.month)
                        self.storage.save_month_history(ym, recs)

                    prev_charging = bool(self.storage.get_summary().get("charging"))
                    self.storage.update_stations_cache(
                        stations,
                        mode_text,
                        cash=cash_val,
                        charging=charging_val,
                    )
                    self.publish_mqtt()
                    if prev_charging != bool(charging_val):
                        self._reschedule_event.set()
                    summary = self.storage.get_summary()
                    self.sync_status_text = (
                        f"완료 ({summary['station_count']}곳 · 사용가능 {summary['total_available']}/{summary['total_chargers']}대)"
                    )
                    _LOGGER.info(
                        "상태 갱신 완료: %d곳, 사용가능 %d/%d대, 캐시=%s원, 충전중=%s",
                        summary["station_count"],
                        summary["total_available"],
                        summary["total_chargers"],
                        summary["cash"],
                        summary["charging"],
                    )
                    return {"ok": True, "summary": summary}
            except Exception as err:
                self.last_error = str(err)
                self.sync_status_text = f"오류: {err}"
                _LOGGER.error("충전소 조회 오류: %s", err)
                return {"ok": False, "error": str(err)}
            finally:
                self.sync_in_progress = False

    async def sync_history_months(self, months: list[tuple[int, int]]) -> dict[str, Any]:
        """지정된 월 목록[(year, month), ...]의 이용내역을 순차 조회(지연 적용)해 캐시에 저장한다."""
        if self._sync_lock.locked():
            return {"ok": False, "error": "이미 조회가 진행 중입니다."}
        if not (self.username and self.password):
            return {"ok": False, "error": "이용내역 조회는 K+CHARGER 회원 계정이 필요합니다."}

        async with self._sync_lock:
            self.sync_in_progress = True
            self.last_error = ""
            try:
                async with KChargerClient(
                    username=self.username,
                    password=self.password,
                    request_delay_seconds=self.request_delay_seconds,
                ) as client:
                    is_member, _ = await client.ensure_session()
                    if not is_member:
                        return {"ok": False, "error": "회원 로그인에 실패했습니다."}

                    total_recs = 0
                    for idx, (y, m) in enumerate(months, start=1):
                        if self._stop_event.is_set():
                            break
                        ym = f"{y:04d}-{m:02d}"
                        self.sync_status_text = f"이용내역 조회 중 ({idx}/{len(months)}): {ym}"
                        recs = await client.fetch_usage_history_month(y, m)
                        self.storage.save_month_history(ym, recs)
                        total_recs += len(recs)

                    self.publish_mqtt()
                    self.sync_status_text = f"이용내역 {len(months)}개월({total_recs}건) 조회 완료"
                    return {"ok": True, "months": len(months), "records": total_recs}
            except Exception as err:
                self.last_error = str(err)
                _LOGGER.error("이용내역 조회 오류: %s", err)
                return {"ok": False, "error": str(err)}
            finally:
                self.sync_in_progress = False

    async def search_stations(self, keyword: str) -> list[dict[str, Any]]:
        async with KChargerClient(
            username=self.username,
            password=self.password,
            request_delay_seconds=self.request_delay_seconds,
        ) as client:
            await client.ensure_session()
            return await client.search_stations(keyword, limit=30)

    def publish_mqtt(self) -> None:
        if self.mqtt:
            self.mqtt.publish_state(self.storage)

    def _effective_interval_minutes(self) -> tuple[int, bool]:
        """현재 충전중 여부에 따라 적용할 자동 조회 주기(분)와 충전중 여부를 반환."""
        is_charging = bool(self.storage.get_summary().get("charging"))
        if is_charging and self.charging_sync_interval_minutes > 0:
            return min(self.sync_interval_minutes, self.charging_sync_interval_minutes), True
        return self.sync_interval_minutes, False

    async def scheduler_loop(self) -> None:
        if self.sync_interval_minutes <= 0:
            self.next_sync_kst = "수동 모드 (자동 조회 꺼짐)"
            _LOGGER.info("자동 조회 비활성(sync_interval_minutes=0) — 수동 버튼 전용 모드")
            await self._stop_event.wait()
            return

        if self.sync_interval_minutes < 300:
            _LOGGER.warning(
                "현재 자동 조회 주기(%d분)가 권장값(300분 이상)보다 짧습니다. 서버 부하에 유의하세요.",
                self.sync_interval_minutes,
            )

        while not self._stop_event.is_set():
            self._reschedule_event.clear()
            eff_min, is_charging = self._effective_interval_minutes()
            interval_sec = eff_min * 60
            next_dt = now_kst() + timedelta(seconds=interval_sec)
            self.next_sync_kst = next_dt.strftime("%Y-%m-%d %H:%M:%S")
            _LOGGER.info(
                "다음 자동 조회 예정: %s (%d분 후%s)",
                self.next_sync_kst,
                eff_min,
                " · 충전중 단축 주기" if is_charging else "",
            )

            stop_wait = asyncio.create_task(self._stop_event.wait())
            resched_wait = asyncio.create_task(self._reschedule_event.wait())
            done, pending = await asyncio.wait(
                {stop_wait, resched_wait},
                timeout=interval_sec,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for t in pending:
                t.cancel()

            if self._stop_event.is_set():
                break
            if resched_wait in done:
                _LOGGER.info("충전 상태 변경 감지 — 자동 조회 주기를 재계산합니다.")
                continue
            await self.run_sync(manual=False)

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self.storage.load()

        mqtt_host = str(self.options.get("mqtt_host") or "").strip()
        mqtt_port = int(self.options.get("mqtt_port") or 1883)
        mqtt_user = str(self.options.get("mqtt_username") or "").strip()
        mqtt_pass = str(self.options.get("mqtt_password") or "")
        mqtt_prefix = str(self.options.get("mqtt_topic_prefix") or DEFAULT_MQTT_TOPIC_PREFIX)

        if not mqtt_host:
            sup = await _discover_supervisor_mqtt()
            mqtt_host = str(sup.get("host") or "core-mosquitto")
            mqtt_port = int(sup.get("port") or 1883)
            mqtt_user = mqtt_user or str(sup.get("username") or "")
            mqtt_pass = mqtt_pass or str(sup.get("password") or "")

        self.mqtt = MqttBridge(
            host=mqtt_host,
            port=mqtt_port,
            username=mqtt_user,
            password=mqtt_pass,
            topic_prefix=mqtt_prefix,
            loop=loop,
            on_refresh_command=self.handle_mqtt_refresh,
        )
        self.mqtt.start(self.storage)

        web_app = create_web_app(self)
        runner = web.AppRunner(web_app, access_log=None)
        await runner.setup()
        site = web.TCPSite(runner, host="0.0.0.0", port=8099)
        await site.start()
        _LOGGER.info("K+CHARGER Ingress 웹 UI 시작됨 (포트 8099)")

        if not self.storage.has_cache() and (
            (self.username and self.password) or self.storage.get_manual_favorites()
        ):
            _LOGGER.info("초기 캐시가 없어 최초 1회 조회를 실행합니다.")
            asyncio.create_task(self.run_sync(manual=False))
        else:
            _LOGGER.info("기존 캐시를 즉시 사용합니다. 재시작 시 불필요한 외부 조회 생략.")

        sched_task = asyncio.create_task(self.scheduler_loop())

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stop_event.set)
            except NotImplementedError:
                pass

        await self._stop_event.wait()
        sched_task.cancel()
        if self.mqtt:
            self.mqtt.stop()
        await runner.cleanup()
        _LOGGER.info("K+CHARGER 애드온 정상 종료")


def main() -> None:
    options = _load_options()
    level_name = str(options.get("log_level", "info")).upper()
    level = getattr(logging, level_name, logging.INFO)

    log_handler = MemoryLogHandler(max_entries=250)
    log_handler.setFormatter(logging.Formatter("%(message)s"))

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logging.getLogger().addHandler(log_handler)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)

    _LOGGER.info("K+CHARGER 전기차 충전소 애드온 v%s 시작", ADDON_VERSION)
    service = KChargerAddonService(options, log_handler)
    asyncio.run(service.start())


if __name__ == "__main__":
    main()
