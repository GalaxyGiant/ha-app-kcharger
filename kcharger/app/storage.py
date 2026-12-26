"""K+CHARGER 영구 저장소 (/data/state.json, /data/cache.json, /data/history.json).

- state.json: 수동 추가한 즐겨찾기(단골) 충전소 목록
- cache.json: 마지막 조회한 단골 충전소·충전기 상태 + 보유캐시 + 진행중 충전 여부
- history.json: 월별 이용내역 캐시 및 월별 집계(Wh, kWh, 금액, 충전 횟수)
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from .const import now_kst, now_kst_str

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
        history_path: str | Path = "/data/history.json",
    ) -> None:
        self._state_path = Path(state_path)
        self._cache_path = Path(cache_path)
        self._history_path = Path(history_path)
        self.state: dict[str, Any] = {
            "manual_favorites": [],
        }
        self.cache: dict[str, Any] = {
            "last_updated_kst": None,
            "login_mode": "미조회",
            "cash": None,
            "charging": False,
            "stations": [],
        }
        self.history: dict[str, Any] = {
            "months": {},  # {"2026-11": {"updated_at": "...", "records": [...]}}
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
                    self.cache["cash"] = raw.get("cash")
                    self.cache["charging"] = bool(raw.get("charging", False))
                    self.cache["stations"] = list(raw.get("stations") or [])
            except Exception as err:
                _LOGGER.error("cache.json 로드 실패: %s", err)

        if self._history_path.exists():
            try:
                raw = json.loads(self._history_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("months"), dict):
                    self.history["months"] = raw["months"]
            except Exception as err:
                _LOGGER.error("history.json 로드 실패: %s", err)

        _LOGGER.info(
            "저장소 로드 완료: 수동 즐겨찾기 %d곳, 캐시 충전소 %d곳, 이용내역 %d개월",
            len(self.state["manual_favorites"]),
            len(self.cache["stations"]),
            len(self.history["months"]),
        )

    def save_state(self) -> None:
        _atomic_write(self._state_path, self.state)

    def save_cache(self) -> None:
        _atomic_write(self._cache_path, self.cache)

    def save_history(self) -> None:
        _atomic_write(self._history_path, self.history)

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
            self.cache["stations"] = [
                s
                for s in self.cache.get("stations", [])
                if not (str(s.get("sid")) == sid_str and s.get("source") == "manual")
            ]
            self.save_cache()
            return True
        return False

    def update_stations_cache(
        self,
        stations: list[dict[str, Any]],
        login_mode: str,
        *,
        cash: int | None = None,
        charging: bool = False,
    ) -> None:
        self.cache["last_updated_kst"] = now_kst_str()
        self.cache["login_mode"] = login_mode
        if cash is not None:
            self.cache["cash"] = cash
        self.cache["charging"] = bool(charging)
        self.cache["stations"] = stations
        self.save_cache()

    def save_month_history(self, ym: str, records: list[dict[str, Any]]) -> None:
        self.history.setdefault("months", {})[ym] = {
            "updated_at": now_kst_str(),
            "records": records,
        }
        self.save_history()

    def get_monthly_stats(self) -> dict[str, Any]:
        """저장된 월별 이용내역을 월별로 집계(Wh, kWh, 금액, 횟수)해 반환한다."""
        months_map = self.history.get("months") or {}
        monthly: list[dict[str, Any]] = []
        for ym in sorted(months_map.keys()):
            entry = months_map[ym] or {}
            recs = entry.get("records") or []
            total_wh = round(sum(float(r.get("wh") or 0) for r in recs), 1)
            total_cost = int(sum(int(r.get("cost_won") or 0) for r in recs))
            monthly.append(
                {
                    "month": ym,
                    "count": len(recs),
                    "total_wh": total_wh,
                    "total_kwh": round(total_wh / 1000.0, 2),
                    "total_cost_won": total_cost,
                    "updated_at": entry.get("updated_at"),
                }
            )

        cur_ym = now_kst().strftime("%Y-%m")
        cur_stat = next((m for m in monthly if m["month"] == cur_ym), None) or {
            "month": cur_ym,
            "count": 0,
            "total_wh": 0.0,
            "total_kwh": 0.0,
            "total_cost_won": 0,
            "updated_at": None,
        }
        return {
            "current_month": cur_stat,
            "monthly": monthly,
            "months_detail": months_map,
        }

    def get_summary(self) -> dict[str, Any]:
        stations = self.cache.get("stations") or []
        total_chargers = sum(int(s.get("total_count") or 0) for s in stations)
        total_available = sum(int(s.get("available_count") or 0) for s in stations)
        total_charging = sum(int(s.get("charging_count") or 0) for s in stations)
        return {
            "last_updated_kst": self.cache.get("last_updated_kst"),
            "login_mode": self.cache.get("login_mode", "미조회"),
            "cash": self.cache.get("cash"),
            "charging": bool(self.cache.get("charging", False)),
            "station_count": len(stations),
            "total_chargers": total_chargers,
            "total_available": total_available,
            "total_charging": total_charging,
            "any_available": total_available > 0,
            "stations": stations,
        }
