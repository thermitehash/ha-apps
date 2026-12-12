"""Home Assistant Core through the Supervisor proxy: states, time zone, stream."""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
SUPERVISOR_CORE = "http://supervisor/core"


class HomeAssistantError(Exception):
    """Core couldn't be reached or answered with an error."""


class HomeAssistant:
    """Small REST/websocket client; one shared HTTP session."""

    def __init__(self, token: str, base: str = SUPERVISOR_CORE) -> None:
        """Create; ``base`` is Core's root (``.../core``), REST is under ``/api``."""
        self.base = base.rstrip("/")
        self._token = token
        self._session: aiohttp.ClientSession | None = None

    @property
    def auth_header(self) -> str:
        """For ffmpeg's ``-headers`` when pulling HLS through the proxy."""
        return f"Authorization: Bearer {self._token}\r\n"

    def _http(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=15),
                headers={"Authorization": f"Bearer {self._token}"},
            )
        return self._session

    async def close(self) -> None:
        """Close the HTTP session."""
        if self._session is not None:
            await self._session.close()

    async def _get(self, path: str) -> Any:
        try:
            async with self._http().get(f"{self.base}/api{path}") as resp:
                if resp.status == 404:
                    return None
                if resp.status >= 400:
                    raise HomeAssistantError(f"GET {path}: HTTP {resp.status}")
                return await resp.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"GET {path}: {err!r}") from err

    async def set_switch(self, entity_id: str, on: bool) -> None:
        """Turn a switch on or off (a microphone's stream switch)."""
        service = "turn_on" if on else "turn_off"
        path = f"/services/switch/{service}"
        try:
            async with self._http().post(
                f"{self.base}/api{path}", json={"entity_id": entity_id}
            ) as resp:
                if resp.status >= 400:
                    raise HomeAssistantError(f"POST {path}: HTTP {resp.status}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"POST {path}: {err!r}") from err

    async def states(self, entity_ids: list[str]) -> dict[str, str]:
        """Return the current state of each entity (a missing one is left out)."""
        result: dict[str, str] = {}
        for entity_id in entity_ids:
            body = await self._get(f"/states/{entity_id}")
            if isinstance(body, dict) and "state" in body:
                result[entity_id] = str(body["state"])
        return result

    async def areas(self) -> list[dict[str, Any]]:
        """Home Assistant areas with the entities in each, sorted by name."""
        template = (
            "{% set ns = namespace(out=[]) %}{% for a in areas() %}"
            "{% set ns.out = ns.out + [{'id': a, 'name': area_name(a),"
            " 'entities': area_entities(a)}] %}{% endfor %}{{ ns.out | to_json }}"
        )
        try:
            async with self._http().post(
                f"{self.base}/api/template", json={"template": template}
            ) as resp:
                if resp.status >= 400:
                    raise HomeAssistantError(f"POST /template: HTTP {resp.status}")
                body = json.loads(await resp.text())
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"POST /template: {err!r}") from err
        areas = [
            {
                "id": str(a["id"]),
                "name": str(a.get("name") or a["id"]),
                "entities": [str(e) for e in a.get("entities") or []],
            }
            for a in body or []
            if isinstance(a, dict) and a.get("id")
        ]
        return sorted(areas, key=lambda a: a["name"].lower())

    async def place_device(self, identifier: str, area_id: str) -> bool | None:
        """Put the MQTT device ``identifier`` in ``area_id``.

        True: moved; False: already there; None: the device isn't registered yet.
        """
        devices = await self.ws({"type": "config/device_registry/list"})
        for device in devices or []:
            ids = device.get("identifiers") or []
            if not any(list(i) == ["mqtt", identifier] for i in ids):
                continue
            if device.get("area_id") == area_id:
                return False
            await self.ws(
                {
                    "type": "config/device_registry/update",
                    "device_id": device["id"],
                    "area_id": area_id,
                }
            )
            return True
        return None

    async def all_states(self) -> list[dict[str, Any]]:
        """Every entity's state object (for the setup page's pickers)."""
        body = await self._get("/states")
        return [s for s in body or [] if isinstance(s, dict) and "entity_id" in s]

    async def time_zone(self) -> str:
        """Core's configured time zone (e.g. ``America/Chicago``)."""
        body = await self._get("/config")
        zone = body.get("time_zone") if isinstance(body, dict) else None
        if not zone:
            raise HomeAssistantError("Core didn't return a time zone")
        return str(zone)

    async def ws(self, message: dict[str, Any]) -> Any:
        """Send one websocket command; return its result (error -> exception)."""
        ws_url = self.base.replace("http://", "ws://", 1).replace(
            "https://", "wss://", 1
        )
        try:
            async with (
                aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s,
                s.ws_connect(f"{ws_url}/websocket", max_msg_size=8 * 1024 * 1024) as ws,
            ):
                if (await ws.receive_json()).get("type") != "auth_required":
                    raise HomeAssistantError("Unexpected websocket greeting")
                await ws.send_json({"type": "auth", "access_token": self._token})
                if (await ws.receive_json()).get("type") != "auth_ok":
                    raise HomeAssistantError("Home Assistant refused the token")
                await ws.send_json({"id": 1, **message})
                answer = await ws.receive_json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"{message.get('type')}: {err!r}") from err
        if not answer.get("success"):
            error = (answer.get("error") or {}).get("message", "unknown error")
            raise HomeAssistantError(f"{message.get('type')}: {error}")
        return answer.get("result")

    async def hls_url(self, camera_entity: str) -> str:
        """Ask Core to start the camera's HLS stream; full URL via the proxy."""
        try:
            result = await self.ws(
                {"type": "camera/stream", "entity_id": camera_entity, "format": "hls"}
            )
        except HomeAssistantError as err:
            raise HomeAssistantError(f"{camera_entity} has no stream: {err}") from err
        return f"{self.base}{result['url']}"
