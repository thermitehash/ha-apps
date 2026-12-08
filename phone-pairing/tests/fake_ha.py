"""A tiny fake of Core's websocket + REST API for the commands the app uses."""

from __future__ import annotations

import copy
import re
from typing import Any

from aiohttp import web

TOKEN = "test-token"


def sample() -> dict[str, Any]:
    """Two paired devices (one new, one named), three people."""
    return {
        "devices": [
            {
                "id": "dev_station",
                "name": "IRK Capture",
                "name_by_user": None,
                "config_entries": ["entry_esphome"],
            },
            {
                "id": "dev_new",
                "name": "Private BLE Device fabf11",
                "name_by_user": None,
                "config_entries": ["entry_new"],
                "created_at": 1796578260.13,
            },
            {
                "id": "dev_named",
                "name": "Private BLE Device 0a1b2c",
                "name_by_user": "Heather's iPhone",
                "config_entries": ["entry_named"],
                "created_at": 1796500000.0,
            },
            {
                "id": "dev_other",
                "name": "Kitchen light",
                "name_by_user": None,
                "config_entries": ["entry_zwave"],
            },
        ],
        "entities": [
            {
                "entity_id": "device_tracker.private_ble_device_fabf11",
                "platform": "private_ble_device",
                "device_id": "dev_new",
            },
            {
                "entity_id": "sensor.private_ble_device_fabf11_estimated_distance",
                "platform": "private_ble_device",
                "device_id": "dev_new",
            },
            {
                "entity_id": "device_tracker.private_ble_device_0a1b2c",
                "platform": "private_ble_device",
                "device_id": "dev_named",
            },
            {
                "entity_id": "light.kitchen",
                "platform": "zwave_js",
                "device_id": "dev_other",
            },
            {
                "entity_id": "button.irk_capture_refresh_ble_identity",
                "platform": "esphome",
                "device_id": "dev_station",
            },
            {
                "entity_id": "text.irk_capture_ble_device_name",
                "platform": "esphome",
                "device_id": "dev_station",
            },
            {
                "entity_id": "switch.irk_capture_ble_advertising",
                "platform": "esphome",
                "device_id": "dev_station",
            },
            {
                "entity_id": "sensor.irk_capture_status",
                "platform": "esphome",
                "device_id": "dev_station",
            },
        ],
        "labels": [
            {"label_id": "llm", "name": "LLM", "icon": "mdi:robot"},
        ],
        "persons": [
            {
                "id": "heather",
                "name": "Heather Smith",
                "device_trackers": [
                    "device_tracker.heather_phone_app",
                    "device_tracker.private_ble_device_0a1b2c",
                ],
            },
            {"id": "jenna", "name": "Jenna Smith", "device_trackers": []},
            {"id": "guest", "name": "Guest", "device_trackers": []},
        ],
        "states": [
            {"entity_id": "device_tracker.private_ble_device_fabf11", "state": "home"},
            {
                "entity_id": "device_tracker.private_ble_device_0a1b2c",
                "state": "not_home",
            },
            {"entity_id": "text.irk_capture_ble_device_name", "state": "WoodbinePair"},
            {"entity_id": "switch.irk_capture_ble_advertising", "state": "on"},
            {"entity_id": "sensor.irk_capture_status", "state": "advertising"},
            {
                "entity_id": "button.irk_capture_refresh_ble_identity",
                "state": "unknown",
            },
        ],
    }


class FakeHA:
    """Serve ``/api/websocket`` and ``/api/config/config_entries/entry/{id}``."""

    def __init__(self) -> None:
        self.data = sample()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.fail: str | None = None
        self.app = web.Application()
        self.app.router.add_get("/api/websocket", self.websocket)
        self.app.router.add_delete(
            "/api/config/config_entries/entry/{entry_id}", self.delete_entry
        )
        self.app.router.add_post("/api/config/config_entries/flow", self.flow_start)
        self.app.router.add_post(
            "/api/config/config_entries/flow/{flow_id}", self.flow_submit
        )
        self.app.router.add_delete(
            "/api/config/config_entries/flow/{flow_id}", self.flow_delete
        )
        #: Private BLE Device behaviour: IRKs already configured, and how many
        #: submits answer irk_not_found before the phone is "heard".
        self.known_irks: set[str] = set()
        self.not_found_before_heard = 0
        self.subscribers: list[web.WebSocketResponse] = []
        self.subscribed = 0

    def _authed(self, request: web.Request) -> bool:
        return request.headers.get("Authorization") == f"Bearer {TOKEN}"

    async def flow_start(self, request: web.Request) -> web.Response:
        if not self._authed(request):
            return web.Response(status=401)
        body = await request.json()
        self.calls.append(("flow start", body))
        return web.json_response(
            {
                "type": "form",
                "flow_id": "flow1",
                "handler": body["handler"],
                "step_id": "user",
                "errors": {},
            }
        )

    async def flow_submit(self, request: web.Request) -> web.Response:
        if not self._authed(request):
            return web.Response(status=401)
        body = await request.json()
        self.calls.append(("flow submit", {"flow_id": request.match_info["flow_id"]}))
        irk = body["irk"]
        if irk in self.known_irks:
            return web.json_response({"type": "abort", "reason": "already_configured"})
        if self.not_found_before_heard > 0:
            self.not_found_before_heard -= 1
            return web.json_response(
                {
                    "type": "form",
                    "flow_id": "flow1",
                    "errors": {"base": "irk_not_found"},
                }
            )
        self.known_irks.add(irk)
        return web.json_response({"type": "create_entry", "title": "AA:BB"})

    async def flow_delete(self, request: web.Request) -> web.Response:
        self.calls.append(("flow delete", {"flow_id": request.match_info["flow_id"]}))
        return web.json_response({})

    async def fire(self, event_type: str, data: dict[str, Any]) -> None:
        for ws in list(self.subscribers):
            await ws.send_json(
                {
                    "id": 1,
                    "type": "event",
                    "event": {"event_type": event_type, "data": data},
                }
            )

    async def delete_entry(self, request: web.Request) -> web.Response:
        if request.headers.get("Authorization") != f"Bearer {TOKEN}":
            return web.Response(status=401)
        entry_id = request.match_info["entry_id"]
        self.calls.append(("DELETE entry", {"entry_id": entry_id}))
        dead = {
            d["id"] for d in self.data["devices"] if entry_id in d["config_entries"]
        }
        self.data["devices"] = [d for d in self.data["devices"] if d["id"] not in dead]
        self.data["entities"] = [
            e for e in self.data["entities"] if e["device_id"] not in dead
        ]
        return web.json_response({"require_restart": False})

    def handle(self, msg: dict[str, Any]) -> Any:  # noqa: PLR0911, PLR0912
        kind = msg["type"]
        fields = {k: v for k, v in msg.items() if k not in ("id", "type")}
        self.calls.append((kind, fields))
        if self.fail == kind:
            raise ValueError("forced failure")
        d = self.data
        if kind == "config/device_registry/list":
            return copy.deepcopy(d["devices"])
        if kind == "config/entity_registry/list":
            return copy.deepcopy(d["entities"])
        if kind == "person/list":
            return {"storage": copy.deepcopy(d["persons"]), "config": []}
        if kind == "get_states":
            return copy.deepcopy(d["states"])
        if kind == "config/label_registry/list":
            return copy.deepcopy(d["labels"])
        if kind == "config/label_registry/create":
            label_id = re.sub(r"[^a-z0-9]+", "_", fields["name"].lower()).strip("_")
            while any(lab["label_id"] == label_id for lab in d["labels"]):
                label_id += "_2"
            label = {"label_id": label_id, **fields}
            d["labels"].append(label)
            return copy.deepcopy(label)
        if kind == "config/label_registry/update":
            for lab in d["labels"]:
                if lab["label_id"] == fields["label_id"]:
                    lab.update({k: v for k, v in fields.items() if k != "label_id"})
                    return copy.deepcopy(lab)
            raise ValueError("label not found")
        if kind == "config/device_registry/update":
            for dev in d["devices"]:
                if dev["id"] == fields["device_id"]:
                    if "name_by_user" in fields:
                        dev["name_by_user"] = fields["name_by_user"]
                    if "labels" in fields:
                        unknown = set(fields["labels"]) - {
                            lab["label_id"] for lab in d["labels"]
                        }
                        if unknown:
                            raise ValueError(f"unknown labels {unknown}")
                        dev["labels"] = list(fields["labels"])
                    return dev
            raise ValueError("device not found")
        if kind == "call_service":
            target = (fields.get("target") or {}).get("entity_id")
            new = {
                ("switch", "turn_on"): "on",
                ("switch", "turn_off"): "off",
            }.get((fields["domain"], fields["service"]))
            if fields["service"] == "set_value":
                new = fields["service_data"]["value"]
            for state in d["states"]:
                if new is not None and state["entity_id"] == target:
                    state["state"] = new
            return {"context": {}}
        if kind == "person/update":
            for person in d["persons"]:
                if person["id"] == fields["person_id"]:
                    # Core's UPDATE schema defaults device_trackers to [].
                    person["device_trackers"] = list(fields.get("device_trackers", []))
                    return person
            raise ValueError("person not found")
        raise ValueError(f"unknown command {kind}")

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(max_msg_size=0)
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        if auth.get("access_token") != TOKEN:
            await ws.send_json({"type": "auth_invalid"})
            await ws.close()
            return ws
        await ws.send_json({"type": "auth_ok"})
        async for raw in ws:
            msg = raw.json()
            if msg["type"] == "subscribe_events":
                self.calls.append(
                    ("subscribe_events", {"event_type": msg["event_type"]})
                )
                self.subscribers.append(ws)
                self.subscribed += 1
                await ws.send_json(
                    {"id": msg["id"], "type": "result", "success": True, "result": None}
                )
                continue
            try:
                result = self.handle(msg)
            except ValueError as err:
                await ws.send_json(
                    {
                        "id": msg["id"],
                        "type": "result",
                        "success": False,
                        "error": {"code": "err", "message": str(err)},
                    }
                )
            else:
                await ws.send_json(
                    {
                        "id": msg["id"],
                        "type": "result",
                        "success": True,
                        "result": result,
                    }
                )
        return ws
