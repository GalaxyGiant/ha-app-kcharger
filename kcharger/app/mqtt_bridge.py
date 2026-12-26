"""Home Assistant MQTT Discovery 및 수동 갱신 버튼 브릿지."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable

import paho.mqtt.client as mqtt

from .const import ADDON_NAME, ADDON_VERSION
from .storage import KChargerStorage

_LOGGER = logging.getLogger(__name__)


class MqttBridge:
    """K+CHARGER 충전소 상태·보유캐시·충전중·월별 집계 MQTT Discovery 브릿지."""

    def __init__(
        self,
        host: str,
        port: int,
        username: str,
        password: str,
        topic_prefix: str,
        loop: asyncio.AbstractEventLoop,
        on_refresh_command: Callable[[], None],
    ) -> None:
        self.host = host
        self.port = port
        self.username = username
        self.password = password
        self.prefix = topic_prefix.strip("/") or "kcharger"
        self.loop = loop
        self.on_refresh_command = on_refresh_command
        self.is_connected = False
        self._published_station_sids: set[str] = set()
        self._storage_ref: KChargerStorage | None = None

        self._client = mqtt.Client(
            callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"{self.prefix}_ha_addon",
        )
        if self.username:
            self._client.username_pw_set(self.username, self.password)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message
        self._client.will_set(f"{self.prefix}/availability", "offline", retain=True)

    def _device_info(self) -> dict[str, Any]:
        return {
            "identifiers": [f"{self.prefix}_addon"],
            "name": ADDON_NAME,
            "manufacturer": "Klinelex (K+CHARGER)",
            "model": "EV Charger Monitor Add-on",
            "sw_version": ADDON_VERSION,
        }

    def start(self, storage: KChargerStorage) -> None:
        self._storage_ref = storage
        try:
            _LOGGER.info("MQTT 브로커 연결 시도: %s:%d", self.host, self.port)
            self._client.connect_async(self.host, self.port, keepalive=60)
            self._client.loop_start()
        except Exception as err:
            _LOGGER.error("MQTT 시작 실패: %s", err)

    def stop(self) -> None:
        try:
            if self.is_connected:
                self._client.publish(f"{self.prefix}/availability", "offline", retain=True)
            self._client.loop_stop()
            self._client.disconnect()
        except Exception:
            pass

    def _on_connect(self, client: Any, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
        if str(rc) in ("0", "Success"):
            self.is_connected = True
            _LOGGER.info("MQTT 브로커 연결 성공 (%s:%d)", self.host, self.port)
            client.publish(f"{self.prefix}/availability", "online", retain=True)
            client.subscribe(f"{self.prefix}/command/refresh")
            self._publish_base_discovery()
            if self._storage_ref:
                self.publish_state(self._storage_ref)
        else:
            _LOGGER.error("MQTT 연결 실패: rc=%s", rc)

    def _on_disconnect(self, client: Any, userdata: Any, flags: Any, rc: Any, props: Any = None) -> None:
        self.is_connected = False
        _LOGGER.warning("MQTT 연결 끊김 (rc=%s)", rc)

    def _on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        topic = msg.topic
        if topic == f"{self.prefix}/command/refresh":
            _LOGGER.info("MQTT 수동 갱신 버튼 명령 수신 (%s)", topic)
            self.loop.call_soon_threadsafe(self.on_refresh_command)

    def _pub(self, topic: str, payload: Any, retain: bool = True) -> None:
        if not self.is_connected:
            return
        body = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
        self._client.publish(topic, body, retain=retain)

    def _publish_base_discovery(self) -> None:
        dev = self._device_info()
        avail_topic = f"{self.prefix}/availability"

        # 1) 전체 사용가능 대수 센서
        self._pub(
            f"homeassistant/sensor/{self.prefix}_total_available/config",
            {
                "name": "K+CHARGER 전체 사용가능",
                "unique_id": f"{self.prefix}_total_available",
                "default_entity_id": f"sensor.{self.prefix}_total_available",
                "state_topic": f"{self.prefix}/total/state",
                "json_attributes_topic": f"{self.prefix}/total/attributes",
                "availability_topic": avail_topic,
                "unit_of_measurement": "대",
                "state_class": "measurement",
                "icon": "mdi:ev-station",
                "device": dev,
            },
        )

        # 2) 사용가능 충전기 존재 여부
        self._pub(
            f"homeassistant/binary_sensor/{self.prefix}_any_available/config",
            {
                "name": "K+CHARGER 충전 가능 여부",
                "unique_id": f"{self.prefix}_any_available",
                "default_entity_id": f"binary_sensor.{self.prefix}_any_available",
                "state_topic": f"{self.prefix}/any_available/state",
                "payload_on": "ON",
                "payload_off": "OFF",
                "availability_topic": avail_topic,
                "icon": "mdi:ev-plug-type1",
                "device": dev,
            },
        )

        # 3) 현재 내 차량 충전중 여부 (메인 '진행중인 충전이 있습니다')
        self._pub(
            f"homeassistant/binary_sensor/{self.prefix}_charging/config",
            {
                "name": "K+CHARGER 진행중인 충전",
                "unique_id": f"{self.prefix}_charging",
                "default_entity_id": f"binary_sensor.{self.prefix}_charging",
                "state_topic": f"{self.prefix}/charging/state",
                "payload_on": "ON",
                "payload_off": "OFF",
                "device_class": "battery_charging",
                "availability_topic": avail_topic,
                "icon": "mdi:car-electric",
                "device": dev,
            },
        )

        # 4) 보유캐시
        self._pub(
            f"homeassistant/sensor/{self.prefix}_cash/config",
            {
                "name": "K+CHARGER 보유캐시",
                "unique_id": f"{self.prefix}_cash",
                "default_entity_id": f"sensor.{self.prefix}_cash",
                "state_topic": f"{self.prefix}/cash/state",
                "availability_topic": avail_topic,
                "unit_of_measurement": "원",
                "state_class": "measurement",
                "icon": "mdi:cash",
                "device": dev,
            },
        )

        # 5) 당월 누적 충전량 (Wh)
        self._pub(
            f"homeassistant/sensor/{self.prefix}_monthly_wh/config",
            {
                "name": "K+CHARGER 당월 충전량",
                "unique_id": f"{self.prefix}_monthly_wh",
                "default_entity_id": f"sensor.{self.prefix}_monthly_wh",
                "state_topic": f"{self.prefix}/monthly_wh/state",
                "json_attributes_topic": f"{self.prefix}/monthly/attributes",
                "availability_topic": avail_topic,
                "unit_of_measurement": "Wh",
                "state_class": "measurement",
                "icon": "mdi:lightning-bolt",
                "device": dev,
            },
        )

        # 6) 당월 누적 충전금액 (원)
        self._pub(
            f"homeassistant/sensor/{self.prefix}_monthly_cost/config",
            {
                "name": "K+CHARGER 당월 충전금액",
                "unique_id": f"{self.prefix}_monthly_cost",
                "default_entity_id": f"sensor.{self.prefix}_monthly_cost",
                "state_topic": f"{self.prefix}/monthly_cost/state",
                "json_attributes_topic": f"{self.prefix}/monthly/attributes",
                "availability_topic": avail_topic,
                "unit_of_measurement": "원",
                "state_class": "measurement",
                "icon": "mdi:currency-krw",
                "device": dev,
            },
        )

        # 7) 수동 새로고침 버튼
        self._pub(
            f"homeassistant/button/{self.prefix}_refresh/config",
            {
                "name": "K+CHARGER 충전소 새로고침",
                "unique_id": f"{self.prefix}_refresh",
                "default_entity_id": f"button.{self.prefix}_refresh",
                "command_topic": f"{self.prefix}/command/refresh",
                "payload_press": "REFRESH",
                "availability_topic": avail_topic,
                "icon": "mdi:refresh",
                "device": dev,
            },
        )

    def publish_state(self, storage: KChargerStorage) -> None:
        if not self.is_connected:
            return
        summary = storage.get_summary()
        hist_stats = storage.get_monthly_stats()
        cur_m = hist_stats["current_month"]
        stations = summary["stations"]
        dev = self._device_info()
        avail_topic = f"{self.prefix}/availability"

        self._pub(f"{self.prefix}/total/state", str(summary["total_available"]))
        self._pub(
            f"{self.prefix}/total/attributes",
            {
                "station_count": summary["station_count"],
                "total_chargers": summary["total_chargers"],
                "total_available": summary["total_available"],
                "total_charging": summary["total_charging"],
                "cash": summary["cash"],
                "charging": summary["charging"],
                "last_updated_kst": summary["last_updated_kst"],
                "login_mode": summary["login_mode"],
                "stations": [
                    {
                        "sid": s.get("sid"),
                        "name": s.get("name"),
                        "available": s.get("available_count", 0),
                        "total": s.get("total_count", 0),
                    }
                    for s in stations
                ],
            },
        )
        self._pub(f"{self.prefix}/any_available/state", "ON" if summary["any_available"] else "OFF")
        self._pub(f"{self.prefix}/charging/state", "ON" if summary["charging"] else "OFF")
        if summary["cash"] is not None:
            self._pub(f"{self.prefix}/cash/state", str(summary["cash"]))

        # 당월 충전량/금액 및 월별 요약
        self._pub(f"{self.prefix}/monthly_wh/state", str(cur_m.get("total_wh", 0)))
        self._pub(f"{self.prefix}/monthly_cost/state", str(cur_m.get("total_cost_won", 0)))
        self._pub(
            f"{self.prefix}/monthly/attributes",
            {
                "month": cur_m.get("month"),
                "count": cur_m.get("count", 0),
                "total_wh": cur_m.get("total_wh", 0),
                "total_kwh": cur_m.get("total_kwh", 0),
                "total_cost_won": cur_m.get("total_cost_won", 0),
                "updated_at": cur_m.get("updated_at"),
                "monthly_history": hist_stats["monthly"][-12:],
            },
        )

        # 충전소별 개별 센서 Discovery 및 상태 발행
        current_sids: set[str] = set()
        for s in stations:
            sid = str(s.get("sid") or "").strip()
            if not sid:
                continue
            current_sids.add(sid)
            name = str(s.get("name") or f"충전소 {sid}")
            uid = f"{self.prefix}_station_{sid}_available"
            self._pub(
                f"homeassistant/sensor/{uid}/config",
                {
                    "name": f"{name} 사용가능",
                    "unique_id": uid,
                    "default_entity_id": f"sensor.{uid}",
                    "state_topic": f"{self.prefix}/station/{sid}/state",
                    "json_attributes_topic": f"{self.prefix}/station/{sid}/attributes",
                    "availability_topic": avail_topic,
                    "unit_of_measurement": "대",
                    "state_class": "measurement",
                    "icon": "mdi:ev-station",
                    "device": dev,
                },
            )
            self._pub(f"{self.prefix}/station/{sid}/state", str(s.get("available_count", 0)))
            self._pub(
                f"{self.prefix}/station/{sid}/attributes",
                {
                    "sid": sid,
                    "name": name,
                    "address": s.get("address", ""),
                    "operating_hours": s.get("operating_hours", ""),
                    "use_type": s.get("use_type", ""),
                    "total_count": s.get("total_count", 0),
                    "available_count": s.get("available_count", 0),
                    "charging_count": s.get("charging_count", 0),
                    "cable_connected_count": s.get("cable_connected_count", 0),
                    "offline_count": s.get("offline_count", 0),
                    "source": s.get("source", "manual"),
                    "last_updated_kst": summary["last_updated_kst"],
                    "chargers": [
                        {
                            "no": c.get("charger_no"),
                            "type": c.get("type"),
                            "kw": c.get("capacity_kw"),
                            "connector": c.get("connector"),
                            "status": c.get("status"),
                            "category": c.get("status_category"),
                        }
                        for c in (s.get("chargers") or [])
                    ],
                },
            )

        removed = self._published_station_sids - current_sids
        for old_sid in removed:
            uid = f"{self.prefix}_station_{old_sid}_available"
            self._pub(f"homeassistant/sensor/{uid}/config", "")
        self._published_station_sids = current_sids
