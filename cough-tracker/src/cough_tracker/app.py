"""The tracker: watch the gate, listen while it's open, count, publish."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
import contextlib
from datetime import datetime
import logging
import time
from typing import Any, Protocol
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt

from .audio import StreamError, redact
from .classifier import Scorer
from .config import Options, Room, gate_open
from .detector import CoughDetector
from .discovery import Topics
from .sessions import NAP, NIGHT, Session, Store, classify, summarize

_LOGGER = logging.getLogger(__name__)
#: How often the gate entities are read.
GATE_POLL_S = 15.0
#: When Home Assistant is slow to answer, the last good read of the gate is
#: used for this long; after that the gate counts as closed (fail closed).
GATE_STALE_OK_S = 60.0
#: How often the state topic is refreshed while nothing else changes.
PUBLISH_EVERY_S = 60.0
#: How often the session is saved while listening.
SAVE_EVERY_S = 60.0
STREAM_RETRY_MIN_S = 5.0
#: How long stopping waits for the audio task before leaving it behind.
LISTEN_STOP_TIMEOUT_S = 10.0
STREAM_RETRY_MAX_S = 120.0

AudioSource = Callable[[], AsyncIterator[npt.NDArray[np.float32]]]


class Publisher(Protocol):
    """Where states go (MQTT in the app, a list in tests)."""

    async def publish(self, topic: str, payload: Any, *, retain: bool = True) -> None:
        """Publish one payload."""
        ...


class Tracker:
    """Gate → session → audio → scores → coughs → Home Assistant."""

    def __init__(
        self,
        options: Options,
        room: Room,
        store: Store,
        tz: ZoneInfo,
        *,
        read_gate: Callable[[], Awaitable[dict[str, str]]],
        open_audio: Callable[[], Awaitable[AudioSource]],
        scorer: Scorer,
        publisher: Publisher,
        clock: Callable[[], float] = time.time,
        gate_poll_s: float = GATE_POLL_S,
    ) -> None:
        """Wire the parts; call :meth:`run`."""
        self.options = options
        self.room = room
        self.topics = Topics(room.slug)
        self.store = store
        self.tz = tz
        self.read_gate = read_gate
        self.open_audio = open_audio
        self.scorer = scorer
        self.publisher = publisher
        self.clock = clock
        self.gate_poll_s = gate_poll_s
        self.detector = CoughDetector(room.cough_threshold)
        self.gate_is_open = False
        self.closed_since: float | None = None
        self.status = "idle"
        self.status_detail: dict[str, Any] = {}
        self._listen_task: asyncio.Task[None] | None = None
        # Bumped on every stop: an audio task from an older generation
        # quits at its next step even if it ignored being cancelled.
        self._listen_gen = 0
        self._peaks: deque[tuple[float, float]] = deque()
        self._last_save = 0.0
        self._last_publish = 0.0
        self._lock = asyncio.Lock()
        self._last_states: dict[str, str] = {}
        self._last_read = float("-inf")

    # -- gate ---------------------------------------------------------------

    async def check_gate(self) -> None:
        """Read the gate entities and start, pause or end listening."""
        async with self._lock:
            await self._check_gate()

    async def _check_gate(self) -> None:
        try:
            states = await self.read_gate()
        except Exception as err:  # noqa: BLE001 - see below
            states = None
            error = err
        now = self.clock()
        if states is not None:
            self._last_states, self._last_read = states, now
        elif now - self._last_read <= GATE_STALE_OK_S:
            # A slow answer from Home Assistant: ride it out on the last good
            # read rather than dropping the room for a moment.
            _LOGGER.info(
                "Couldn't read the gate entities (%s); using the read from %.0f s ago",
                error,
                now - self._last_read,
            )
            states = self._last_states
        else:
            _LOGGER.warning("Couldn't read the gate entities: %s", error)
            states = {}
        if not self.store.detection:
            states = {}  # switched off: closed, whatever the room says
        is_open = gate_open(self.room.gate, states)
        # A started session (listening, or paused within the grace) carries
        # on while the keep-listening conditions hold, even if the gate
        # doesn't (sound machine off while the child sleeps in).
        kept = (
            not is_open
            and self.store.current is not None
            and gate_open(self.room.keep_listening, states)
        )
        is_open = is_open or kept
        status_before = self.status
        if is_open != self.gate_is_open:
            conditions = (*self.room.gate, *self.room.keep_listening)
            _LOGGER.info(
                "%s: %s (%s)",
                self.room.name,
                ("kept listening" if kept else "gate open")
                if is_open
                else "gate closed",
                ", ".join(
                    f"{c.entity_id}={states.get(c.entity_id, 'missing')}"
                    for c in dict.fromkeys(conditions)
                ),
            )
        self.gate_is_open = is_open
        if is_open:
            self.closed_since = None
            await self._start_listening(now)
        else:
            if self.closed_since is None:
                self.closed_since = now
            await self._stop_listening(now)
            if (
                self.store.current is not None
                and now - self.closed_since >= self.options.pause_grace_s
            ):
                await self._finish(now)
        await self.publish_state(force=self.status != status_before)

    async def set_detection(self, payload: str) -> None:
        """Handle the room's Cough detection switch (``ON``/``OFF``)."""
        on = payload.upper() == "ON"
        if payload.upper() not in ("ON", "OFF"):
            _LOGGER.warning("%s: ignored detection command %r", self.room.name, payload)
            return
        _LOGGER.info("%s: detection switch set %s", self.room.name, payload.upper())
        async with self._lock:
            await self._set_detection(on)
        if on:
            await self.check_gate()

    async def _set_detection(self, on: bool) -> None:
        if on != self.store.detection:
            _LOGGER.info(
                "%s: cough detection turned %s", self.room.name, "on" if on else "off"
            )
            self.store.detection = on
            self.store.save()
        if not on:
            # Off means off: stop now and close the night or nap now.
            now = self.clock()
            await self._stop_listening(now)
            if self.store.current is not None:
                await self._finish(now)
            await self.publish_state(force=True)
        await self.publish_detection()

    async def publish_detection(self) -> None:
        """Publish the switch state."""
        await self.publisher.publish(
            self.topics.detection, b"ON" if self.store.detection else b"OFF"
        )

    async def _start_listening(self, now: float) -> None:
        if self.store.current is None:
            kind = classify(
                datetime.fromtimestamp(now, self.tz),
                self.options.night_starts,
                self.options.night_ends,
            )
            self.store.current = Session(start=now, kind=kind)
            _LOGGER.info("%s: new %s session", self.room.name, kind)
        self.store.current.listen(now)
        if self._listen_task is None or self._listen_task.done():
            self.detector.reset()
            self._listen_task = asyncio.create_task(
                self._listen(self._listen_gen), name="listen"
            )
            self.status = "listening"
            self.store.save()

    async def _stop_listening(self, now: float) -> None:
        self._listen_gen += 1
        task, self._listen_task = self._listen_task, None
        if task is not None:
            task.cancel()
            # Never wait forever: a stuck audio task must not freeze the
            # gate and the on/off switch (the generation check ends it).
            done, _ = await asyncio.wait({task}, timeout=LISTEN_STOP_TIMEOUT_S)
            if task in done:
                if not task.cancelled() and task.exception() is not None:
                    _LOGGER.debug("Audio task ended with %r", task.exception())
            else:
                _LOGGER.warning(
                    "%s: audio didn't stop within %g s; leaving it to end itself",
                    self.room.name,
                    LISTEN_STOP_TIMEOUT_S,
                )
        if self.store.current is not None:
            if self.store.current.listening_since is not None:
                self.store.current.pause(now)
                self.store.save()
            self.status = "paused"
        else:
            self.status = "idle"
        self.detector.reset()

    async def _finish(self, now: float) -> None:
        summary = self.store.finish(now, self.tz, self.options.episode_gap_s)
        self.store.save()
        self.status = "idle"
        if summary is None:
            return
        _LOGGER.info(
            "%s: %s ended, %d coughs, %d episodes, %d min listened",
            self.room.name,
            summary["kind"],
            summary["coughs"],
            summary["episodes"],
            summary["listening_minutes"],
        )
        await self.publish_history()

    # -- audio --------------------------------------------------------------

    async def _listen(self, gen: int) -> None:
        """Pull audio until cancelled; reconnect with back-off on errors."""
        delay = STREAM_RETRY_MIN_S
        while gen == self._listen_gen:
            try:
                source = await self.open_audio()
                if gen != self._listen_gen:
                    return
                windows = source()
                try:
                    async for window in windows:
                        score = await asyncio.to_thread(self.scorer.score, window)
                        if gen != self._listen_gen:
                            return
                        await self.on_score(self.clock(), score)
                        if self.status != "listening":
                            self.status = "listening"
                            self.status_detail = {}
                            await self.publish_state(force=True)
                        delay = STREAM_RETRY_MIN_S
                finally:
                    # Stop ffmpeg (or the mic) now, not when garbage collected.
                    aclose = getattr(windows, "aclose", None)
                    if aclose is not None:
                        await aclose()
                raise StreamError("Stream ended")
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001 - retry any stream failure
                if gen != self._listen_gen:
                    return
                message = redact(str(err))
                _LOGGER.warning(
                    "%s: audio stream %s; retrying in %.0f s",
                    self.room.name,
                    message,
                    delay,
                )
                self.status = "stream_error"
                self.status_detail = {"error": message}
                self.detector.reset()
                await self.publish_state(force=True)
                await asyncio.sleep(delay)
                delay = min(STREAM_RETRY_MAX_S, delay * 2)

    async def on_score(self, t: float, score: float) -> None:
        """Handle one window's cough score."""
        self._peaks.append((t, score))
        while self._peaks and t - self._peaks[0][0] > 60:
            self._peaks.popleft()
        session = self.store.current
        if session is None:
            return
        cough, possible = self.detector.feed(t, score)
        if possible:
            session.possible += 1
        if cough:
            session.coughs.append(t)
            _LOGGER.debug("Cough (score %.2f)", score)
            await self.publish_state(force=True)
        if t - self._last_save >= SAVE_EVERY_S:
            self._last_save = t
            self.store.save()
        await self.publish_state(force=False)

    # -- publishing ---------------------------------------------------------

    def state_payload(self, now: float) -> dict[str, Any]:
        """Build the shared state JSON every live entity reads."""
        session = self.store.current
        summary = (
            summarize(session, now, self.tz, self.options.episode_gap_s)
            if session
            else None
        )
        coughs = session.coughs if session else []
        return {
            "status": self.status,
            "listening": self.status == "listening",
            "coughs": summary["coughs"] if summary else 0,
            "coughs_last_hour": sum(1 for t in coughs if now - t <= 3600),
            "episodes": summary["episodes"] if summary else 0,
            "longest_quiet_minutes": summary["longest_quiet_minutes"] if summary else 0,
            "last_cough": summary["last_cough"] if summary else None,
            "peak_score": round(max((s for _, s in self._peaks), default=0.0), 2),
        }

    async def publish_state(self, *, force: bool) -> None:
        """Publish live state (at most once a minute unless ``force``)."""
        now = self.clock()
        if not force and now - self._last_publish < PUBLISH_EVERY_S:
            return
        self._last_publish = now
        await self.publisher.publish(self.topics.state, self.state_payload(now))
        await self.publisher.publish(self.topics.status_detail, self.status_detail)
        session = self.store.current
        current = (
            summarize(session, now, self.tz, self.options.episode_gap_s)
            if session
            else {"kind": None}
        )
        await self.publisher.publish(self.topics.current, current)

    async def publish_history(self) -> None:
        """Publish the last night and last nap (with recent rows for trends)."""
        for kind, topic in (
            (NIGHT, self.topics.last_night),
            (NAP, self.topics.last_nap),
        ):
            latest = self.store.latest(kind)
            payload: dict[str, Any] = (
                dict(latest)
                if latest
                else {
                    "coughs": None,
                    "coughs_per_hour": None,
                    "episodes": None,
                    "longest_quiet_minutes": None,
                }
            )
            payload["recent"] = self.store.recent(kind, 14)
            await self.publisher.publish(topic, payload)

    # -- main loop ----------------------------------------------------------

    async def run(self, stop: asyncio.Event) -> None:
        """Poll the gate until ``stop`` is set."""
        await self.publish_history()
        await self.publish_detection()
        await self.publish_state(force=True)
        try:
            while not stop.is_set():
                await self.check_gate()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), self.gate_poll_s)
        finally:
            await self._stop_listening(self.clock())
            self.store.save()
