"""Add phones captured by the IRK pairing station to Private BLE Device.

The station (DerekSeaman/irk-capture on ESPHome) fires ``esphome.irk_captured``
with ``irk``, ``mac``, ``verification`` and ``device_id`` when a phone pairs.
For a verified capture this:

1. rotates the station's Bluetooth address (Refresh BLE Identity) and puts its
   advertised name back, so phones that paired before still see it;
2. adds the key through Private BLE Device's config flow, retrying while no
   Bluetooth scanner has heard the phone yet (``irk_not_found``);
3. raises a persistent notification only when something needs you.

The key itself is never logged or put in a notification.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from dataclasses import dataclass
import logging
import re
from typing import Any, Protocol

from .ha import HomeAssistant, HomeAssistantError

_LOGGER = logging.getLogger(__name__)

EVENT = "esphome.irk_captured"
IRK_RE = re.compile(r"^[0-9a-fA-F]{32}$")
NOTIFY_FAILED = "irk_capture_failed"
NOTIFY_UNVERIFIED = "irk_capture_unverified"


class Session(Protocol):
    """What one capture needs from a Home Assistant connection."""

    async def command(self, type_: str, **fields: Any) -> Any:
        """Send a websocket command and return its result."""

    async def rest(self, method: str, path: str, body: Any = None) -> Any:
        """Call Core's REST API."""


@dataclass(frozen=True)
class Timing:
    """Delays (seconds); tests shrink them."""

    settle: float = 10.0
    after_refresh: float = 5.0
    retry_every: float = 30.0
    attempts: int = 20


async def _service(
    conn: Session, domain: str, service: str, entity_id: str, **data: Any
) -> None:
    await conn.command(
        "call_service",
        domain=domain,
        service=service,
        target={"entity_id": entity_id},
        service_data=data,
    )


async def notify(conn: Session, notification_id: str, title: str, message: str) -> None:
    """Create (or replace) a persistent notification."""
    await conn.command(
        "call_service",
        domain="persistent_notification",
        service="create",
        service_data={
            "notification_id": notification_id,
            "title": title,
            "message": message,
        },
    )


async def dismiss(conn: Session, notification_id: str) -> None:
    """Dismiss a persistent notification (no error if it isn't there)."""
    await conn.command(
        "call_service",
        domain="persistent_notification",
        service="dismiss",
        service_data={"notification_id": notification_id},
    )


async def station_entities(
    conn: Session, device_id: str
) -> tuple[str | None, str | None]:
    """Find the station's Refresh BLE Identity button and BLE Device Name text."""
    entities = await conn.command("config/entity_registry/list")
    button = text = None
    for ent in entities or []:
        if not isinstance(ent, dict) or ent.get("device_id") != device_id:
            continue
        entity_id = str(ent.get("entity_id", ""))
        if entity_id.startswith("button.") and entity_id.endswith(
            "refresh_ble_identity"
        ):
            button = entity_id
        elif entity_id.startswith("text.") and entity_id.endswith("ble_device_name"):
            text = entity_id
    return button, text


async def rotate_station(
    conn: Session,
    device_id: str,
    timing: Timing,
    sleep: Callable[[float], Awaitable[None]],
) -> None:
    """Give the station a new address and keep its advertised name."""
    button, text = await station_entities(conn, device_id)
    if button is None:
        _LOGGER.warning("Station %s has no Refresh BLE Identity button", device_id)
        return
    name = None
    if text is not None:
        states = await conn.command("get_states")
        name = next(
            (
                s.get("state")
                for s in states or []
                if isinstance(s, dict) and s.get("entity_id") == text
            ),
            None,
        )
    await _service(conn, "button", "press", button)
    if text is not None and name and name not in ("unknown", "unavailable"):
        await sleep(timing.after_refresh)
        await _service(conn, "text", "set_value", text, value=name)


async def add_irk(
    conn: Session,
    irk: str,
    timing: Timing,
    sleep: Callable[[float], Awaitable[None]],
) -> dict[str, Any]:
    """Run Private BLE Device's config flow; return the final flow result."""
    start = await conn.rest(
        "POST", "/config/config_entries/flow", {"handler": "private_ble_device"}
    )
    if not isinstance(start, dict) or "flow_id" not in start:
        reason = start.get("reason") if isinstance(start, dict) else None
        return {"type": "abort", "reason": reason or "could_not_start"}
    if start.get("type") != "form":
        return start
    flow = f"/config/config_entries/flow/{start['flow_id']}"
    result: dict[str, Any] = {}
    for attempt in range(timing.attempts):
        answer = await conn.rest("POST", flow, {"irk": irk})
        result = answer if isinstance(answer, dict) else {"type": "abort"}
        if result.get("type") != "form":
            return result
        _LOGGER.info(
            "Private BLE Device: %s (attempt %d of %d)",
            ",".join((result.get("errors") or {}).values()) or "form again",
            attempt + 1,
            timing.attempts,
        )
        if attempt + 1 < timing.attempts:
            await sleep(timing.retry_every)
    with contextlib.suppress(HomeAssistantError):
        await conn.rest("DELETE", flow)
    return result


async def handle_capture(
    conn: Session,
    data: dict[str, Any],
    timing: Timing = Timing(),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> str:
    """Process one capture event; return what happened (for logs and tests)."""
    irk = str(data.get("irk") or "")
    verification = str(data.get("verification") or "unknown")
    device_id = str(data.get("device_id") or "")
    if verification != "verified" or not IRK_RE.match(irk):
        await notify(
            conn,
            NOTIFY_UNVERIFIED,
            "Phone capture not verified",
            f"The pairing station got a key it could not verify ({verification}). "
            "Forget the station in the phone's Bluetooth settings and pair again.",
        )
        return "unverified"
    await sleep(timing.settle)
    if device_id:
        try:
            await rotate_station(conn, device_id, timing, sleep)
        except HomeAssistantError as err:
            _LOGGER.warning("Could not rotate the station's address: %s", err)
    result = await add_irk(conn, irk.lower(), timing, sleep)
    kind = result.get("type")
    if kind == "create_entry":
        await dismiss(conn, NOTIFY_FAILED)
        await dismiss(conn, NOTIFY_UNVERIFIED)
        _LOGGER.info("Added a phone to Private BLE Device")
        return "added"
    if kind == "abort" and result.get("reason") == "already_configured":
        await notify(
            conn,
            NOTIFY_FAILED,
            "Phone already tracked",
            "That phone is already in room tracking, so nothing changed. This is "
            "normal when someone pairs again with the same phone.",
        )
        return "already"
    errors = ", ".join((result.get("errors") or {}).values())
    why = errors or str(result.get("reason") or kind or "unknown")
    hint = (
        " The phone was never heard by a Bluetooth scanner: bring it near a "
        "proxy or the Home Assistant box and pair again."
        if "irk_not_found" in why
        else ""
    )
    await notify(
        conn,
        NOTIFY_FAILED,
        "Phone not added",
        f"Private BLE Device did not accept the phone ({why}).{hint}",
    )
    return f"failed:{why}"


class AutoAdd:
    """Follow capture events for as long as the app runs; reconnect on errors."""

    def __init__(
        self,
        ha: HomeAssistant,
        *,
        timing: Timing = Timing(),
        min_backoff: float = 2.0,
        max_backoff: float = 60.0,
    ) -> None:
        """Create; call :meth:`start`."""
        self.ha = ha
        self.timing = timing
        self.min_backoff = min_backoff
        self.max_backoff = max_backoff
        self._task: asyncio.Task[None] | None = None
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._worker: asyncio.Task[None] | None = None
        self.results: list[str] = []
        self.connected = asyncio.Event()

    def start(self) -> None:
        """Start listening and processing."""
        self._task = asyncio.create_task(self._listen())
        self._worker = asyncio.create_task(self._work())

    async def stop(self) -> None:
        """Stop both tasks."""
        for task in (self._task, self._worker):
            if task is not None:
                task.cancel()
        for task in (self._task, self._worker):
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError):
                    await task

    async def _listen(self) -> None:
        backoff = self.min_backoff
        while True:
            try:
                async with self.ha.connect() as conn:
                    stream = conn.events(EVENT)
                    first = asyncio.ensure_future(anext(stream))
                    self.connected.set()
                    backoff = self.min_backoff
                    _LOGGER.info("Listening for phone captures")
                    data = await first
                    while True:
                        await self._queue.put(data)
                        data = await anext(stream)
            except HomeAssistantError as err:
                self.connected.clear()
                _LOGGER.warning(
                    "Lost Home Assistant (%s); retrying in %.0fs", err, backoff
                )
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, self.max_backoff)

    async def _work(self) -> None:
        while True:
            data = await self._queue.get()
            try:
                async with self.ha.connect() as conn:
                    outcome = await handle_capture(conn, data, self.timing)
            except HomeAssistantError as err:
                outcome = f"error:{err}"
                _LOGGER.error("Could not add the captured phone: %s", err)
            self.results.append(outcome)
            _LOGGER.info("Capture handled: %s", outcome.split(":")[0])
