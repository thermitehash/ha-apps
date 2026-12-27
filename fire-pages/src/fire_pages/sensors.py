"""Two Home Assistant sensors over MQTT: the last call's time, and "recent".

They hold no address, title or patient detail, because Home Assistant records
their history. Both come from the saved calls, so they survive a restart, and
an old page added later doesn't move them.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
import logging
import ssl
from typing import Any

import aiohttp
import aiomqtt

from .current import current_call
from .pipeline import Pipeline

_LOGGER = logging.getLogger(__name__)
SUPERVISOR_MQTT = "http://supervisor/services/mqtt"
STATUS = "fire_pages/status"
LAST_CALL = "fire_pages/last_call"
RECENT = "fire_pages/recent_call"
DISCOVERY = "homeassistant/device/fire_pages/config"
HA_STATUS = "homeassistant/status"


@dataclass(frozen=True)
class Broker:
    """How to reach the MQTT broker."""

    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    ssl: bool = False


async def find_broker(token: str, url: str = SUPERVISOR_MQTT) -> Broker | None:
    """Ask the Supervisor for its broker; None when there isn't one."""
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session,
            session.get(url, headers={"Authorization": f"Bearer {token}"}) as resp,
        ):
            data = (await resp.json()).get("data")
    except aiohttp.ClientError, TimeoutError, ValueError, AttributeError:
        return None
    if not isinstance(data, dict) or not data.get("host"):
        return None
    return Broker(
        str(data["host"]),
        int(data.get("port") or 1883),
        data.get("username") or None,
        data.get("password") or None,
        bool(data.get("ssl")),
    )


def discovery(version: str) -> dict[str, Any]:
    """Describe the sensors to Home Assistant."""
    return {
        "device": {
            "identifiers": ["fire_pages"],
            "name": "Fire Pages",
            "manufacturer": "thermitehash",
            "sw_version": version,
        },
        "origin": {
            "name": "Fire Pages",
            "sw_version": version,
            "support_url": "https://github.com/thermitehash/ha-apps",
        },
        "availability_topic": STATUS,
        "components": {
            "last_call": {
                "p": "sensor",
                "name": "Last call",
                "unique_id": "fire_pages_last_call",
                "default_entity_id": "sensor.fire_pages_last_call",
                "device_class": "timestamp",
                "icon": "mdi:fire-truck",
                "state_topic": LAST_CALL,
            },
            "recent_call": {
                "p": "binary_sensor",
                "name": "Recent call",
                "unique_id": "fire_pages_recent_call",
                "default_entity_id": "binary_sensor.fire_pages_recent_call",
                "icon": "mdi:fire-alert",
                "state_topic": RECENT,
            },
        },
    }


def states(pipeline: Pipeline, now: datetime) -> tuple[dict[str, str], float]:
    """Return each topic's state, and the seconds until one changes by itself."""
    current = current_call(pipeline.store.all())
    if current is None:
        return {LAST_CALL: "None", RECENT: "OFF"}, 3600.0
    minutes = pipeline.prefs.now.recent_minutes
    recent = current.recent(minutes, now)
    left = (current.started + timedelta(minutes=minutes) - now).total_seconds()
    return (
        {LAST_CALL: current.started.isoformat(), RECENT: "ON" if recent else "OFF"},
        max(1.0, min(left, 3600.0)) if recent else 3600.0,
    )


class Sensors:
    """Keeps the sensors up to date, reconnecting when the broker restarts."""

    def __init__(
        self, pipeline: Pipeline, broker: Broker, version: str, *, retry: float = 30
    ) -> None:
        """Remember what to report, and where."""
        self._pipeline = pipeline
        self._broker = broker
        self._version = version
        self._retry = retry
        self._changed = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Connect in the background."""
        self._pipeline.store.on_change = self._changed.set
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Disconnect; the sensors then read unavailable."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        broker = self._broker
        while True:
            try:
                async with aiomqtt.Client(
                    broker.host,
                    broker.port,
                    username=broker.username,
                    password=broker.password,
                    identifier="fire_pages",
                    tls_params=aiomqtt.TLSParameters(cert_reqs=ssl.CERT_REQUIRED)
                    if broker.ssl
                    else None,
                    will=aiomqtt.Will(STATUS, "offline", qos=1, retain=True),
                ) as client:
                    await client.subscribe(HA_STATUS, qos=1)
                    listener = asyncio.create_task(self._watch(client))
                    try:
                        await self._report(client, listener)
                    finally:
                        listener.cancel()
                        with contextlib.suppress(aiomqtt.MqttError):
                            await client.publish(STATUS, "offline", qos=1, retain=True)
            except aiomqtt.MqttError as err:
                _LOGGER.warning("MQTT connection lost or refused: %s", err)
            await asyncio.sleep(self._retry)

    async def _watch(self, client: aiomqtt.Client) -> None:
        """Wake the report when Home Assistant restarts."""
        async for message in client.messages:
            if message.payload == b"online":
                self._changed.set()

    async def _report(
        self, client: aiomqtt.Client, listener: asyncio.Task[None]
    ) -> None:
        config = json.dumps(discovery(self._version))
        while True:
            self._changed.clear()
            now, wait = states(self._pipeline, datetime.now().astimezone())
            for topic, text in ({DISCOVERY: config, STATUS: "online"} | now).items():
                await client.publish(topic, text, qos=1, retain=True)
            waiter = asyncio.create_task(self._changed.wait())
            done, _ = await asyncio.wait(
                {waiter, listener}, timeout=wait, return_when=asyncio.FIRST_COMPLETED
            )
            waiter.cancel()
            if listener in done:
                listener.result()  # Raises when the connection was lost.
                return
