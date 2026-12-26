"""Home Assistant client: websocket events, REST and speech-to-text.

Inside the app the Supervisor proxies Core at ``ws://supervisor/core/websocket``
and accepts ``SUPERVISOR_TOKEN``.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import itertools
import json
from types import TracebackType
from typing import Any, Self

import aiohttp

SUPERVISOR_WS = "ws://supervisor/core/websocket"


def rest_base(ws_url: str) -> str:
    """Websocket URL -> REST API base (``.../core/websocket`` -> ``.../core/api``)."""
    head, _, tail = ws_url.rstrip("/").rpartition("/")
    scheme_fixed = head.replace("wss://", "https://", 1).replace("ws://", "http://", 1)
    if tail != "websocket":
        raise ValueError(f"Not a websocket URL: {ws_url}")
    return scheme_fixed + ("/api" if scheme_fixed.endswith("/core") else "")


class HomeAssistantError(Exception):
    """Home Assistant could not be reached or answered with an error."""


class Connection:
    """An authenticated websocket session; use ``async with``."""

    def __init__(self, url: str, token: str, *, timeout: float = 15.0) -> None:
        """Create; connects on enter."""
        self.url = url
        self._token = token
        self._timeout = timeout
        self._session: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)

    async def __aenter__(self) -> Self:
        """Connect and authenticate."""
        self._session = aiohttp.ClientSession()
        try:
            # max_msg_size=0: a real install's get_states / registry lists are
            # far above aiohttp's 4 MiB default.
            self._ws = await self._session.ws_connect(
                self.url,
                timeout=aiohttp.ClientWSTimeout(ws_close=self._timeout),
                max_msg_size=0,
                heartbeat=30,
            )
            hello = await self._receive()
            if hello.get("type") != "auth_required":
                raise HomeAssistantError(f"Unexpected greeting: {hello.get('type')}")
            await self._ws.send_json({"type": "auth", "access_token": self._token})
            answer = await self._receive()
            if answer.get("type") != "auth_ok":
                raise HomeAssistantError("Home Assistant refused the token")
        except (aiohttp.ClientError, TimeoutError) as err:
            await self._close()
            raise HomeAssistantError(f"Could not connect: {err!r}") from err
        except HomeAssistantError:
            await self._close()
            raise
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Close the connection."""
        await self._close()

    async def _close(self) -> None:
        if self._ws is not None:
            await self._ws.close()
            self._ws = None
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _receive(self) -> dict[str, Any]:
        assert self._ws is not None
        msg = await self._ws.receive(timeout=self._timeout)
        if msg.type != aiohttp.WSMsgType.TEXT:
            raise HomeAssistantError(f"Connection closed ({msg.type.name})")
        data = msg.json()
        if not isinstance(data, dict):
            raise HomeAssistantError("Malformed message")
        return data

    async def command(self, type_: str, **fields: Any) -> Any:
        """Send one command and return its result."""
        assert self._ws is not None
        msg_id = next(self._ids)
        try:
            await self._ws.send_json({"id": msg_id, "type": type_, **fields})
            while True:
                answer = await self._receive()
                if answer.get("id") == msg_id and answer.get("type") == "result":
                    break
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"{type_} failed: {err!r}") from err
        if not answer.get("success"):
            error = answer.get("error") or {}
            raise HomeAssistantError(
                f"{type_}: {error.get('message') or error.get('code') or 'failed'}"
            )
        return answer.get("result")

    async def events(self, event_type: str) -> AsyncIterator[dict[str, Any]]:
        """Subscribe to ``event_type`` and yield each event's ``data``.

        Use a dedicated connection: commands can't share it while iterating.
        """
        await self.command("subscribe_events", event_type=event_type)
        while True:
            assert self._ws is not None
            msg = await self._ws.receive()
            if msg.type != aiohttp.WSMsgType.TEXT:
                raise HomeAssistantError(f"Connection closed ({msg.type.name})")
            body = msg.json()
            if isinstance(body, dict) and body.get("type") == "event":
                data = (body.get("event") or {}).get("data")
                if isinstance(data, dict):
                    yield data

    async def rest(self, method: str, path: str, body: Any = None) -> Any:
        """Call Core's REST API (``path`` below ``/api``); return the JSON."""
        assert self._session is not None
        try:
            async with self._session.request(
                method,
                rest_base(self.url) + path,
                json=body,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=aiohttp.ClientTimeout(total=self._timeout),
            ) as resp:
                text = await resp.text()
                if resp.status >= 400:
                    raise HomeAssistantError(f"{method} {path}: HTTP {resp.status}")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise HomeAssistantError(f"{method} {path} failed: {err!r}") from err
        try:
            return json.loads(text) if text else None
        except ValueError as err:
            raise HomeAssistantError(f"{method} {path}: not JSON") from err

    async def transcribe(self, entity_id: str, wav: bytes, language: str) -> str:
        """Send a 16 kHz mono WAV to a speech-to-text entity; return the text."""
        assert self._session is not None
        path = f"/stt/{entity_id}"
        try:
            async with self._session.post(
                rest_base(self.url) + path,
                data=wav,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "X-Speech-Content": (
                        "format=wav; codec=pcm; sample_rate=16000; bit_rate=16; "
                        f"channel=1; language={language}"
                    ),
                },
                timeout=aiohttp.ClientTimeout(total=self._timeout),
            ) as resp:
                if resp.status >= 400:
                    raise HomeAssistantError(f"{entity_id}: HTTP {resp.status}")
                body = await resp.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise HomeAssistantError(f"{entity_id} failed: {err!r}") from err
        text = body.get("text") if isinstance(body, dict) else None
        if not isinstance(text, str) or body.get("result") != "success":
            raise HomeAssistantError(f"{entity_id} could not make out any speech")
        return text.strip()


class HomeAssistant:
    """Opens a :class:`Connection` per operation."""

    def __init__(self, url: str, token: str) -> None:
        """Remember where Core is."""
        self.url = url
        self._token = token

    def connect(self, *, timeout: float = 15.0) -> Connection:
        """Return an unopened connection (``async with ha.connect() as c``)."""
        return Connection(self.url, self._token, timeout=timeout)
