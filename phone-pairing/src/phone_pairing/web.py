"""Ingress web page and JSON API.

Only the Supervisor's ingress proxy (172.30.32.2) may connect, unless the
allow list says otherwise (tests, local development). Every write needs the
per-start CSRF token the page is served with.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import html
import json
import logging
from pathlib import Path
import secrets
from typing import Any

from aiohttp import web

from . import service
from .ha import HomeAssistant, HomeAssistantError

_LOGGER = logging.getLogger(__name__)

INGRESS_PROXY = "172.30.32.2"
STATIC_DIR = Path(__file__).parent / "static"
ALLOW_KEY: web.AppKey[frozenset[str]] = web.AppKey("allow", frozenset)


class PairingWeb:
    """The aiohttp application."""

    def __init__(
        self,
        ha: HomeAssistant,
        version: str,
        *,
        allow: frozenset[str] = frozenset({INGRESS_PROXY}),
    ) -> None:
        """Build routes."""
        self.ha = ha
        self.version = version
        self.token = secrets.token_urlsafe(24)
        self.app = web.Application(middlewares=[self._guard])
        self.app[ALLOW_KEY] = allow
        r = self.app.router
        r.add_get("/", self.index)
        r.add_get("/api/phones", self.api_phones)
        r.add_post("/api/phones/{device_id}", self.api_save)
        r.add_post("/api/phones/{device_id}/remove", self.api_remove)
        r.add_post("/api/stations/{device_id}", self.api_station)
        r.add_post("/api/people/{person_id}/color", self.api_color)
        self._runner: web.AppRunner | None = None

    async def start(self, host: str, port: int) -> None:
        """Serve on ``host:port``."""
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, host, port).start()
        _LOGGER.info("Phone Pairing page listening on %s:%d (ingress)", host, port)

    async def stop(self) -> None:
        """Stop serving."""
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @web.middleware
    async def _guard(
        self,
        request: web.Request,
        handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
    ) -> web.StreamResponse:
        allow = request.app[ALLOW_KEY]
        if "*" not in allow and request.remote not in allow:
            _LOGGER.warning("Refused request from %s (not ingress)", request.remote)
            raise web.HTTPForbidden(text="Open Phone Pairing from Home Assistant")
        if request.method == "POST" and request.headers.get("X-CSRF") != self.token:
            raise web.HTTPForbidden(text="Reload the page and try again")
        return await handler(request)

    async def index(self, request: web.Request) -> web.Response:
        """Serve the page with the ingress prefix and CSRF token baked in."""
        base = request.headers.get("X-Ingress-Path", "").rstrip("/")
        boot = {"base": base, "csrf": self.token, "version": self.version}
        page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        page = page.replace(
            "__BOOT__", html.escape(json.dumps(boot), quote=True)
        ).replace("__VERSION__", html.escape(self.version))
        return web.Response(
            text=page,
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    async def _run(
        self, op: Callable[[service.Commands], Awaitable[dict[str, Any]]]
    ) -> web.Response:
        try:
            async with self.ha.connect() as conn:
                return web.json_response(await op(conn))
        except service.PairingError as err:
            return web.json_response({"error": str(err)}, status=400)
        except HomeAssistantError as err:
            _LOGGER.error("Home Assistant error: %s", err)
            return web.json_response(
                {"error": f"Home Assistant said: {err}"}, status=502
            )

    async def api_phones(self, request: web.Request) -> web.Response:
        """Phones and people."""

        async def op(conn: service.Commands) -> dict[str, Any]:
            return service.build_view(await service.read(conn))

        return await self._run(op)

    async def api_save(self, request: web.Request) -> web.Response:
        """Rename one device, set its kind and set (or clear) its person."""
        device_id = request.match_info["device_id"]
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return web.json_response({"error": "Bad request"}, status=400)
        name = body.get("name")
        person = body.get("person_id") or None
        kind = body.get("kind") or None
        color = body.get("color") or None
        if (
            not isinstance(name, str)
            or not (person is None or isinstance(person, str))
            or not (kind is None or isinstance(kind, str))
            or not (color is None or isinstance(color, str))
        ):
            return web.json_response({"error": "Bad request"}, status=400)

        async def op(conn: service.Commands) -> dict[str, Any]:
            return await service.save(
                conn, device_id, name, person, kind=kind, color=color
            )

        return await self._run(op)

    async def api_remove(self, request: web.Request) -> web.Response:
        """Remove a replaced phone from tracking."""
        device_id = request.match_info["device_id"]

        async def op(conn: service.Commands) -> dict[str, Any]:
            return await service.remove(conn, device_id)

        return await self._run(op)

    async def api_color(self, request: web.Request) -> web.Response:
        """Set a person's colour (their owner label's colour)."""
        person_id = request.match_info["person_id"]
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("color"), str):
            return web.json_response({"error": "Bad request"}, status=400)

        async def op(conn: service.Commands) -> dict[str, Any]:
            return await service.set_color(conn, person_id, body["color"])

        return await self._run(op)

    async def api_station(self, request: web.Request) -> web.Response:
        """Control the pairing station (advertising, new address, name)."""
        device_id = request.match_info["device_id"]
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict) or not isinstance(body.get("action"), str):
            return web.json_response({"error": "Bad request"}, status=400)
        name = body.get("name")
        if name is not None and not isinstance(name, str):
            return web.json_response({"error": "Bad request"}, status=400)

        async def op(conn: service.Commands) -> dict[str, Any]:
            return await service.station_action(conn, device_id, body["action"], name)

        return await self._run(op)
