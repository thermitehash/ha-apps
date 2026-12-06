"""A tiny fake of Core's websocket + REST API for the commands the app uses."""

from __future__ import annotations

import copy
from typing import Any

from aiohttp import web

TOKEN = "test-token"


def sample() -> dict[str, Any]:
    """Two paired devices (one new, one named), three people."""
    return {
        "devices": [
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

    def handle(self, msg: dict[str, Any]) -> Any:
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
        if kind == "config/device_registry/update":
            for dev in d["devices"]:
                if dev["id"] == fields["device_id"]:
                    dev["name_by_user"] = fields["name_by_user"]
                    return dev
            raise ValueError("device not found")
        if kind == "person/update":
            for person in d["persons"]:
                if person["id"] == fields["person_id"]:
                    # Core's UPDATE schema defaults device_trackers to [].
                    person["device_trackers"] = list(fields.get("device_trackers", []))
                    return person
            raise ValueError("person not found")
        raise ValueError(f"unknown command {kind}")

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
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
