"""Setup page (Home Assistant ingress): rooms, cameras, gate entities, live check.

Serves one static page and a small JSON API on the ingress port. Saving
writes the app's own options through the Supervisor (validated the same way
as at start-up) and restarts the app, so the page and the Configuration tab
always agree. A saved RTSP stream URL is never sent to the browser.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
import copy
from dataclasses import dataclass
import ipaddress
import json
import logging
from pathlib import Path
import re
from typing import Any

import aiohttp
from aiohttp import web

from .config import ConfigError, parse_condition, parse_gate, parse_options

_LOGGER = logging.getLogger(__name__)

INGRESS_PORT = 8099
#: The Supervisor's ingress proxy; nothing else may reach the page.
INGRESS_PEER = "172.30.32.2"
PAGE = Path(__file__).parent / "web" / "index.html"
#: An ESPHome microphone flashed with the Cough Tracker package exposes a
#: switch named "Cough Tracker stream".
MIC_SUFFIX = "_cough_tracker_stream"
#: Domains offered for gate conditions (anything else can still be typed).
GATE_DOMAINS = (
    "binary_sensor",
    "cover",
    "media_player",
    "switch",
    "input_boolean",
    "light",
    "fan",
    "lock",
    "sensor",
    "input_select",
    "select",
    "climate",
)
_GLOBAL_KEYS = (
    "cough_threshold",
    "pause_grace_minutes",
    "episode_gap_seconds",
    "night_starts",
    "night_ends",
    "keep_days",
    "log_level",
)

StatesReader = Callable[[], Awaitable[list[dict[str, Any]]]]
AreasReader = Callable[[], Awaitable[list[dict[str, Any]]]]
OptionsWriter = Callable[[dict[str, Any]], Awaitable[None]]
Restarter = Callable[[], Awaitable[None]]


@dataclass(slots=True)
class SetupDeps:
    """What the page needs from the app; swapped for fakes in tests."""

    options_path: Path
    read_states: StatesReader
    write_options: OptionsWriter
    restart: Restarter
    allowed_peers: tuple[str, ...] = (INGRESS_PEER,)
    #: Home Assistant areas (id, name, entities); the page picks a room from these.
    read_areas: AreasReader | None = None


def _read_options(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError):
        return {"rooms": []}
    return raw if isinstance(raw, dict) else {"rooms": []}


def public_options(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Options for the browser: stream URLs replaced by ``stream_url_set``."""
    out = {k: raw[k] for k in _GLOBAL_KEYS if k in raw}
    rooms = []
    for i, room in enumerate(raw.get("rooms") or []):
        if not isinstance(room, Mapping):
            continue
        public = {k: v for k, v in room.items() if k != "stream_url"}
        public["id"] = i
        public["stream_url_set"] = bool(room.get("stream_url"))
        rooms.append(public)
    out["rooms"] = rooms
    return out


def merge_options(
    current: Mapping[str, Any], sent: Mapping[str, Any]
) -> dict[str, Any]:
    """Build the options to save from what the page sent.

    A room keeps its saved stream URL when the page leaves the field empty
    (``id`` names the saved room it came from); ``clear_stream_url`` drops it.
    """
    old_rooms = [r for r in current.get("rooms") or [] if isinstance(r, Mapping)]
    merged: dict[str, Any] = {
        k: copy.deepcopy(current[k]) for k in _GLOBAL_KEYS if k in current
    }
    for key in _GLOBAL_KEYS:
        if key in sent:
            merged[key] = sent[key]
    rooms: list[dict[str, Any]] = []
    for room in sent.get("rooms") or []:
        if not isinstance(room, Mapping):
            raise ConfigError("Each room must be an object")
        out: dict[str, Any] = {
            "name": str(room.get("name") or "").strip(),
            "enabled": bool(room.get("enabled", True)),
            "gate": str(room.get("gate") or "").strip(),
        }
        keep = str(room.get("keep_listening") or "").strip()
        if keep:
            out["keep_listening"] = keep
        area = str(room.get("area") or "").strip()
        if area:
            out["area"] = area
        microphone = str(room.get("microphone") or "").strip()
        if microphone:
            out["microphone"] = microphone
        camera = str(room.get("camera_entity") or "").strip()
        if camera:
            out["camera_entity"] = camera
        stream = str(room.get("stream_url") or "").strip()
        src = room.get("id")
        keep_url = not stream and not room.get("clear_stream_url")
        if keep_url and isinstance(src, int) and 0 <= src < len(old_rooms):
            stream = str(old_rooms[src].get("stream_url") or "")
        if stream:
            out["stream_url"] = stream
        if room.get("cough_threshold") not in (None, ""):
            out["cough_threshold"] = float(room["cough_threshold"])
        rooms.append(out)
    merged["rooms"] = rooms
    parse_options(merged)  # same validation as at start-up; raises ConfigError
    return merged


def check_gate(text: str, states: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """Each condition with the entity's state now, and whether the gate is open."""
    rows: list[dict[str, Any]] = []
    error = None
    try:
        conditions = parse_gate(text)
    except ConfigError as err:
        conditions = ()
        error = str(err)
    for cond in conditions:
        state = states.get(cond.entity_id)
        current = None if state is None else str(state.get("state"))
        rows.append(
            {
                "entity_id": cond.entity_id,
                "name": (state or {}).get("attributes", {}).get("friendly_name")
                or cond.entity_id,
                "op": "!=" if cond.negate else "=",
                "state": cond.state,
                "current": current,
                "missing": state is None,
                "met": cond.met(current),
            }
        )
    is_open = bool(rows) and error is None and all(r["met"] for r in rows)
    return {"conditions": rows, "open": is_open, "error": error}


def entity_lists(states: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Cameras and gate-able entities with names and current states."""

    def item(s: Mapping[str, Any]) -> dict[str, Any]:
        attrs = s.get("attributes") or {}
        out: dict[str, Any] = {
            "entity_id": str(s["entity_id"]),
            "name": str(attrs.get("friendly_name") or s["entity_id"]),
            "state": str(s.get("state")),
        }
        if attrs.get("device_class"):
            out["device_class"] = str(attrs["device_class"])
        options = attrs.get("options") or attrs.get("hvac_modes")
        if isinstance(options, list):
            out["options"] = [str(o) for o in options][:50]
        return out

    cameras, gate, mics = [], [], []
    for s in states:
        entity_id = str(s.get("entity_id", ""))
        domain = entity_id.partition(".")[0]
        if domain == "camera":
            cameras.append(item(s))
        elif entity_id.startswith("switch.") and entity_id.endswith(MIC_SUFFIX):
            mic = item(s)
            # "Adeline Mic Cough Tracker stream" -> "Adeline Mic"
            mic["name"] = (
                re.sub(r"\s*Cough Tracker stream$", "", mic["name"]) or mic["name"]
            )
            mics.append(mic)
        elif domain in GATE_DOMAINS:
            gate.append(item(s))

    def key(e: dict[str, Any]) -> str:
        return str(e["name"]).lower()

    return {
        "cameras": sorted(cameras, key=key),
        "microphones": sorted(mics, key=key),
        "entities": sorted(gate, key=key),
    }


_TASKS: set[asyncio.Task[None]] = set()


def _restart_soon(deps: SetupDeps) -> None:
    """Restart after the response has gone out."""

    async def later() -> None:
        await asyncio.sleep(1.0)
        await deps.restart()

    task = asyncio.get_running_loop().create_task(later())
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def _ingress_only(deps: SetupDeps) -> Any:
    allowed = {ipaddress.ip_address(p) for p in deps.allowed_peers}

    @web.middleware
    async def middleware(
        request: web.Request,
        handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
    ) -> web.StreamResponse:
        peer = request.remote or ""
        try:
            ok = ipaddress.ip_address(peer) in allowed
        except ValueError:
            ok = False
        if not ok:
            raise web.HTTPForbidden(
                text="Open Cough Tracker from the Home Assistant sidebar"
            )
        return await handler(request)

    return middleware


def create_app(deps: SetupDeps) -> web.Application:
    """Build the aiohttp application (page + API)."""
    app = web.Application(middlewares=[_ingress_only(deps)], client_max_size=256 * 1024)

    async def index(_: web.Request) -> web.StreamResponse:
        return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})

    async def state(_: web.Request) -> web.Response:
        states = await deps.read_states()
        areas: list[dict[str, Any]] = []
        if deps.read_areas is not None:
            try:
                areas = await deps.read_areas()
            except Exception as err:  # noqa: BLE001 - the page falls back to names
                _LOGGER.warning("Couldn't read Home Assistant areas: %s", err)
        return web.json_response(
            {
                "options": public_options(_read_options(deps.options_path)),
                "areas": areas,
                **entity_lists(states),
            }
        )

    async def check(request: web.Request) -> web.Response:
        body = await request.json()
        states = {str(s["entity_id"]): s for s in await deps.read_states()}
        rooms = body.get("rooms") if isinstance(body, dict) else None
        if not isinstance(rooms, list):
            raise web.HTTPBadRequest(text="rooms: list of gate strings")
        keep = body.get("keep") if isinstance(body.get("keep"), list) else []
        return web.json_response(
            {
                "rooms": [check_gate(str(g or ""), states) for g in rooms],
                "keep": [check_gate(str(k or ""), states) for k in keep],
            }
        )

    async def save(request: web.Request) -> web.Response:
        body = await request.json()
        if not isinstance(body, dict):
            raise web.HTTPBadRequest(text="options object expected")
        try:
            merged = merge_options(_read_options(deps.options_path), body)
        except (ConfigError, ValueError, TypeError) as err:
            return web.json_response({"ok": False, "error": str(err)}, status=400)
        try:
            await deps.write_options(merged)
        except SupervisorError as err:
            return web.json_response({"ok": False, "error": str(err)}, status=502)
        _LOGGER.info("Setup page saved %d room(s); restarting", len(merged["rooms"]))
        _restart_soon(deps)
        return web.json_response({"ok": True})

    async def validate_condition(request: web.Request) -> web.Response:
        try:
            parse_condition(request.query.get("c", ""))
        except ConfigError as err:
            return web.json_response({"ok": False, "error": str(err)})
        return web.json_response({"ok": True})

    app.router.add_get("/", index)
    app.router.add_get("/api/state", state)
    app.router.add_post("/api/check", check)
    app.router.add_post("/api/save", save)
    app.router.add_get("/api/condition", validate_condition)
    return app


class SupervisorError(Exception):
    """The Supervisor refused or couldn't be reached."""


class Supervisor:
    """The app's own Supervisor endpoints: save options, restart."""

    def __init__(self, token: str, base: str = "http://supervisor") -> None:
        """``token`` is SUPERVISOR_TOKEN (needs ``hassio_api: true``)."""
        self._headers = {"Authorization": f"Bearer {token}"}
        self._base = base.rstrip("/")

    async def _post(self, path: str, body: dict[str, Any] | None = None) -> None:
        try:
            async with (
                aiohttp.ClientSession(
                    headers=self._headers, timeout=aiohttp.ClientTimeout(total=30)
                ) as session,
                session.post(f"{self._base}{path}", json=body or {}) as resp,
            ):
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise SupervisorError(f"{path}: {err!r}") from err
        if resp.status >= 400 or (
            isinstance(payload, dict) and payload.get("result") == "error"
        ):
            message = payload.get("message") if isinstance(payload, dict) else None
            raise SupervisorError(message or f"{path}: HTTP {resp.status}")

    async def set_options(self, options: dict[str, Any]) -> None:
        """Save the app's options (the Supervisor checks them against the schema)."""
        await self._post("/addons/self/options", {"options": options})

    async def restart(self) -> None:
        """Restart the app so the new rooms take effect."""
        await self._post("/addons/self/restart")


async def serve(deps: SetupDeps, port: int = INGRESS_PORT) -> web.AppRunner:
    """Start the page on ``port``; returns the runner to clean up."""
    runner = web.AppRunner(create_app(deps), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    _LOGGER.info("Setup page ready (open Cough Tracker in the sidebar)")
    return runner
