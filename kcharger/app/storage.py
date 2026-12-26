"""K+CHARGER 영구 저장소 (/data/state.json, /data/cache.json).

- state.json: 사용자가 웹 UI에서 수동으로 추가한 즐겨찾기(단골) 충전소 목록
- cache.json: 마지막으로 조회한 단골 충전소·충전기 상태 캐시 (재시작 시 외부 조회 없이 즉시 활용)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from .const import now_kst_str

_LOGGER = logging.getLogger(__name__)


def _atomic_write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


class KChargerStorage:
    def __init__(
        self,
        state_path: str | Path = "/data/state.json",
        cache_path: str | Path = "/data/cache.json",
    ) -> None:
        self._state_path = Path(state_path)
        self._cache_path = Path(cache_path)
        self.state: dict[str, Any] = {
            "manual_favorites": [],  # [{sid, name, address}]
        }
        self.cache: dict[str, Any] = {
            "last_updated_kst": None,
            "login_mode": "미조회",
            "stations": [],
        }

    def load(self) -> None:
        if self._state_path.exists():
            try:
                raw = json.loads(self._state_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.state["manual_favorites"] = list(raw.get("manual_favorites") or [])
            except Exception as err:
                _LOGGER.error("state.json 로드 실패: %s", err)

        if self._cache_path.exists():
            try:
                raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self.cache["last_updated_kst"] = raw.get("last_updated_kst")
                    self.cache["login_mode"] = raw.get("login_mode", "캐시")
                    self.cache["stations"] = list(raw.get("stations") or [])
            except Exception as err:
                _LOGGER.error("cache.json 로드 실패: %s", err)

        _LOGGER.info(
            "저장소 로드 완료: 수동 즐겨찾기 %d곳, 캐시 충전소 %d곳",
            len(self.state["manual_favorites"]),
            len(self.cache["stations"]),
        )

    def save_state(self) -> None:
        _atomic_write(self._state_path, self.state)

    def save_cache(self) -> None:
        _atomic_write(self._cache_path, self.cache)

    def has_cache(self) -> bool:
        return bool(self.cache.get("last_updated_kst"))

    def get_manual_favorites(self) -> list[dict[str, str]]:
        return list(self.state.get("manual_favorites") or [])

    def add_manual_favorite(self, sid: str, name: str = "", address: str = "") -> bool:
        sid_str = str(sid).strip()
        if not sid_str:
            return False
        favs = self.state.setdefault("manual_favorites", [])
        if any(str(f.get("sid")) == sid_str for f in favs):
            return False
        favs.append(
            {
                "sid": sid_str,
                "name": (name or f"충전소 {sid_str}").strip(),
                "address": (address or "").strip(),
            }
        )
        self.save_state()
        return True

    def remove_manual_favorite(self, sid: str) -> bool:
        sid_str = str(sid).strip()
        favs = self.state.setdefault("manual_favorites", [])
        before = len(favs)
        self.state["manual_favorites"] = [f for f in favs if str(f.get("sid")) != sid_str]
        if len(self.state["manual_favorites"]) != before:
            self.save_state()
            # 캐시에서도 수동 전용 항목이면 제거
            self.cache["stations"] = [
                s
                for s in self.cache.get("stations", [])
                if not (str(s.get("sid")) == sid_str and s.get("source") == "manual")
            ]
            self.save_cache()
            return True
        return False

    def update_stations_cache(self, stations: list[dict[str, Any]], login_mode: str) -> None:
        self.cache["last_updated_kst"] = now_kst_str()
        self.cache["login_mode"] = login_mode
        self.cache["stations"] = stations
        self.save_cache()

    def get_summary(self) -> dict[str, Any]:
        stations = self.cache.get("stations") or []
        total_chargers = sum(int(s.get("total_count") or 0) for s in stations)
        total_available = sum(int(s.get("available_count") or 0) for s in stations)
        total_charging = sum(int(s.get("charging_count") or 0) for s in stations)
        return {
            "last_updated_kst": self.cache.get("last_updated_kst"),
            "login_mode": self.cache.get("login_mode", "미조회"),
            "station_count": len(stations),
            "total_chargers": total_chargers,
            "total_available": total_available,
            "total_charging": total_charging,
            "any_available": total_available > 0,
            "stations": stations,
        }
