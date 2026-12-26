"""One MQTT session with reconnect; retained publishes are replayed on connect."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import json
import logging
import ssl
from typing import Any

import aiomqtt

from .config import MqttSettings
from .discovery import AVAILABILITY_TOPIC, HA_STATUS_TOPIC

_LOGGER = logging.getLogger(__name__)
ConnectHandler = Callable[[], Awaitable[None]]
CommandHandler = Callable[[str], Awaitable[None]]


class MqttLink:
    """Keeps the broker connection; remembers the last payload per topic."""

    def __init__(
        self,
        settings: MqttSettings,
        on_connect: ConnectHandler,
        *,
        client_id: str = "cough_tracker",
        max_backoff: float = 60.0,
    ) -> None:
        """Create; call :meth:`start`."""
        self.settings = settings
        self.on_connect = on_connect
        self.client_id = client_id
        self.max_backoff = max_backoff
        self._client: aiomqtt.Client | None = None
        self._last: dict[str, bytes] = {}
        self._task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()
        self._commands: dict[str, CommandHandler] = {}
        self._running: set[asyncio.Task[None]] = set()
        self.connected = asyncio.Event()

    def on_command(self, topic: str, handler: CommandHandler) -> None:
        """Call ``handler`` with the text of each message on ``topic``."""
        self._commands[topic] = handler

    def start(self) -> None:
        """Connect in the background."""
        self._task = asyncio.create_task(self._run(), name="mqtt")

    async def stop(self) -> None:
        """Say offline and disconnect."""
        self._stopping.set()
        if self._client is not None:
            with contextlib.suppress(aiomqtt.MqttError, TimeoutError):
                await self._client.publish(
                    AVAILABILITY_TOPIC, b"offline", qos=1, retain=True
                )
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def publish(self, topic: str, payload: Any, *, retain: bool = True) -> None:
        """Publish JSON (or bytes); kept and re-sent after a reconnect."""
        data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        if retain:
            self._last[topic] = data
        client = self._client
        if client is None:
            return
        try:
            await client.publish(topic, data, qos=1, retain=retain)
        except (aiomqtt.MqttError, TimeoutError) as err:
            _LOGGER.debug("Publish to %s deferred: %s", topic, err)

    async def _run(self) -> None:
        failures = 0
        while not self._stopping.is_set():
            try:
                async with aiomqtt.Client(
                    hostname=self.settings.host,
                    port=self.settings.port,
                    username=self.settings.username,
                    password=self.settings.password,
                    identifier=self.client_id,
                    keepalive=30,
                    timeout=5.0,
                    tls_params=(
                        aiomqtt.TLSParameters(cert_reqs=ssl.CERT_REQUIRED)
                        if self.settings.ssl
                        else None
                    ),
                    will=aiomqtt.Will(
                        AVAILABILITY_TOPIC, b"offline", qos=1, retain=True
                    ),
                ) as client:
                    self._client = client
                    failures = 0
                    await client.subscribe(HA_STATUS_TOPIC, qos=1)
                    for topic in self._commands:
                        await client.subscribe(topic, qos=1)
                    await client.publish(
                        AVAILABILITY_TOPIC, b"online", qos=1, retain=True
                    )
                    _LOGGER.info(
                        "MQTT connected to %s:%d",
                        self.settings.host,
                        self.settings.port,
                    )
                    self.connected.set()
                    await self._replay(client)
                    async for message in client.messages:
                        topic = str(message.topic)
                        if topic == HA_STATUS_TOPIC and message.payload == b"online":
                            # Core restarted: discovery and states again.
                            await self._replay(client)
                        elif topic in self._commands:
                            # Handled beside the loop, so a slow handler
                            # never holds up the next message (or a ping).
                            task = asyncio.create_task(
                                self._command(topic, message.payload),
                                name=f"mqtt command {topic}",
                            )
                            self._running.add(task)
                            task.add_done_callback(self._running.discard)
            except aiomqtt.MqttError as err:
                if self._stopping.is_set():
                    break
                failures += 1
                _LOGGER.warning("MQTT connection lost or refused: %s", err)
            finally:
                self._client = None
                self.connected.clear()
            delay = min(self.max_backoff, 2.0 ** min(failures, 6))
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stopping.wait(), delay)

    async def _command(self, topic: str, payload: Any) -> None:
        text = (
            payload.decode(errors="replace")
            if isinstance(payload, bytes | bytearray)
            else str(payload)
        )
        try:
            await self._commands[topic](text.strip())
        except Exception:
            _LOGGER.exception("Error handling %s", topic)

    async def _replay(self, client: aiomqtt.Client) -> None:
        try:
            await self.on_connect()
        except Exception:
            _LOGGER.exception("Error preparing MQTT discovery")
        for topic, data in list(self._last.items()):
            await client.publish(topic, data, qos=1, retain=True)
