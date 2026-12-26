import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt
import pytest

from cough_tracker.app import AudioSource, Tracker
from cough_tracker.audio import StreamError
from cough_tracker.config import parse_options
from cough_tracker.discovery import Topics
from cough_tracker.sessions import Store

TZ = ZoneInfo("America/Chicago")
T = Topics("room")
STATE_TOPIC = T.state
LAST_NIGHT_TOPIC = T.last_night
DOOR, SHADE, HATCH = "binary_sensor.door", "cover.shade", "media_player.hatch"
OPEN = {DOOR: "off", SHADE: "closed", HATCH: "playing"}


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class Recorder:
    def __init__(self) -> None:
        self.last: dict[str, Any] = {}

    async def publish(self, topic: str, payload: Any, *, retain: bool = True) -> None:
        self.last[topic] = payload


class Feed:
    """Audio windows pushed by the test; scores scripted per window."""

    def __init__(self, clock: Clock) -> None:
        self.clock = clock
        self.queue: asyncio.Queue[float | Exception] = asyncio.Queue()
        self.opens = 0

    async def open(self) -> AudioSource:
        self.opens += 1

        async def source() -> AsyncIterator[npt.NDArray[np.float32]]:
            while True:
                item = await self.queue.get()
                if isinstance(item, Exception):
                    raise item
                yield np.full(4, item, dtype=np.float32)

        return source


class Scorer:
    def score(self, window: npt.NDArray[np.float32]) -> float:
        return float(window[0])


def make(
    tmp_path: Path, start: datetime, keep_listening: str = ""
) -> tuple[Tracker, Clock, Feed, Recorder, dict[str, str]]:
    options = parse_options(
        {
            "rooms": [
                {
                    "name": "Room",
                    "gate": f"{DOOR}=off, {SHADE}=closed, {HATCH}=playing",
                    "keep_listening": keep_listening,
                    "camera_entity": "camera.room",
                }
            ]
        }
    )
    clock = Clock(start.timestamp())
    feed = Feed(clock)
    rec = Recorder()
    states: dict[str, str] = {}

    async def read_gate() -> dict[str, str]:
        return dict(states)

    tracker = Tracker(
        options,
        options.rooms[0],
        Store(tmp_path / "s.json", 90),
        TZ,
        read_gate=read_gate,
        open_audio=feed.open,
        scorer=Scorer(),
        publisher=rec,
        clock=clock,
    )
    return tracker, clock, feed, rec, states


async def push(tracker: Tracker, feed: Feed, clock: Clock, scores: list[float]) -> None:
    for s in scores:
        clock.t += 0.5
        await feed.queue.put(s)
        for _ in range(50):
            await asyncio.sleep(0.001)
            if feed.queue.empty():
                break
    await asyncio.sleep(0.02)


async def test_never_listens_while_gate_is_closed(tmp_path: Path) -> None:
    tracker, _clock, feed, rec, states = make(
        tmp_path, datetime(2026, 12, 7, 19, tzinfo=TZ)
    )
    states.update({**OPEN, DOOR: "on"})
    await tracker.check_gate()
    assert feed.opens == 0 and tracker.store.current is None
    assert rec.last[STATE_TOPIC]["status"] == "idle"


async def test_night_with_a_door_check_and_morning_summary(tmp_path: Path) -> None:
    tracker, clock, feed, rec, states = make(
        tmp_path, datetime(2026, 12, 7, 19, tzinfo=TZ)
    )
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    assert feed.opens == 1
    assert tracker.store.current is not None and tracker.store.current.kind == "night"
    await push(tracker, feed, clock, [0.0, 0.8, 0.8, 0.0, 0.0, 0.9, 0.0])
    assert len(tracker.store.current.coughs) == 2
    assert rec.last[STATE_TOPIC]["coughs"] == 2
    assert rec.last[STATE_TOPIC]["listening"] is True

    # Parent opens the door for 4 minutes: paused, same session.
    clock.t += 3600
    states[DOOR] = "on"
    await tracker.check_gate()
    assert tracker.status == "paused" and tracker._listen_task is None
    clock.t += 240
    states[DOOR] = "off"
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    assert feed.opens == 2
    await push(tracker, feed, clock, [0.7, 0.0])
    assert len(tracker.store.current.coughs) == 3

    # 7 AM: sound machine stops; the night ends after the 10 min grace.
    clock.t = datetime(2026, 12, 8, 7, tzinfo=TZ).timestamp()
    states[HATCH] = "idle"
    await tracker.check_gate()
    assert tracker.store.current is not None
    clock.t += 599
    await tracker.check_gate()
    assert tracker.store.current is not None
    clock.t += 2
    await tracker.check_gate()
    assert tracker.store.current is None
    night = rec.last[LAST_NIGHT_TOPIC]
    assert night["coughs"] == 3 and night["date"] == "2026-12-07"
    assert night["recent"][-1]["coughs"] == 3
    assert rec.last[STATE_TOPIC]["status"] == "idle"


async def test_nap_is_kept_apart(tmp_path: Path) -> None:
    tracker, _clock, _feed, _rec, states = make(
        tmp_path, datetime(2026, 12, 7, 13, tzinfo=TZ)
    )
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    assert tracker.store.current is not None and tracker.store.current.kind == "nap"


async def test_stream_error_is_reported_and_retried(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cough_tracker.app.STREAM_RETRY_MIN_S", 0.01)
    tracker, clock, feed, rec, states = make(
        tmp_path, datetime(2026, 12, 7, 20, tzinfo=TZ)
    )
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    await feed.queue.put(StreamError("ffmpeg exited (1): rtsps://h:7441/SECRET"))
    await asyncio.sleep(0.005)
    assert tracker.status == "stream_error"
    assert "SECRET" not in str(rec.last[T.status_detail])
    await asyncio.sleep(0.05)
    assert feed.opens >= 2
    await push(tracker, feed, clock, [0.0])
    assert tracker.status == "listening"
    stop = asyncio.Event()
    stop.set()
    await tracker.run(stop)


async def test_gate_read_failure_closes_the_gate(tmp_path: Path) -> None:
    tracker, _clock, feed, _rec, _states = make(
        tmp_path, datetime(2026, 12, 7, 20, tzinfo=TZ)
    )

    async def broken() -> dict[str, str]:
        raise RuntimeError("core restarting")

    tracker.read_gate = broken
    await tracker.check_gate()
    assert feed.opens == 0 and tracker.gate_is_open is False


async def test_slow_home_assistant_reuses_the_last_read_for_a_minute(
    tmp_path: Path,
) -> None:
    tracker, clock, _feed, _rec, states = make(
        tmp_path, datetime(2026, 12, 7, 20, tzinfo=TZ)
    )
    states.update({DOOR: "off", SHADE: "closed", HATCH: "playing"})
    await tracker.check_gate()
    assert tracker.gate_is_open is True
    good = tracker.read_gate

    async def slow() -> dict[str, str]:
        raise TimeoutError

    tracker.read_gate = slow
    clock.t += 45
    await tracker.check_gate()
    assert tracker.gate_is_open is True and tracker.status == "listening"
    clock.t += 30  # 75 s since the last good read: fail closed
    await tracker.check_gate()
    assert tracker.gate_is_open is False
    tracker.read_gate = good
    await tracker.check_gate()
    assert tracker.gate_is_open is True
    await tracker._stop_listening(clock.t)


async def test_two_rooms_are_independent(tmp_path: Path) -> None:
    options = parse_options(
        {
            "rooms": [
                {
                    "name": "A",
                    "gate": "media_player.a=playing",
                    "camera_entity": "camera.a",
                },
                {
                    "name": "B",
                    "gate": "media_player.b=playing",
                    "camera_entity": "camera.b",
                },
            ]
        }
    )
    clock = Clock(datetime(2026, 12, 7, 21, tzinfo=TZ).timestamp())
    rec = Recorder()
    feeds = {r.slug: Feed(clock) for r in options.rooms}
    states = {"media_player.a": "playing", "media_player.b": "idle"}

    async def read_gate() -> dict[str, str]:
        return dict(states)

    trackers = [
        Tracker(
            options,
            r,
            Store(tmp_path / f"{r.slug}.json", 90),
            TZ,
            read_gate=read_gate,
            open_audio=feeds[r.slug].open,
            scorer=Scorer(),
            publisher=rec,
            clock=clock,
        )
        for r in options.rooms
    ]
    for t in trackers:
        await t.check_gate()
    await asyncio.sleep(0.01)
    assert feeds["a"].opens == 1 and feeds["b"].opens == 0
    await push(trackers[0], feeds["a"], clock, [0.9, 0.0])
    assert rec.last[Topics("a").state]["coughs"] == 1
    assert rec.last[Topics("b").state]["coughs"] == 0
    assert rec.last[Topics("b").state]["status"] == "idle"
    stop = asyncio.Event()
    stop.set()
    for t in trackers:
        await t.run(stop)


async def test_keep_listening_until_the_door_opens(tmp_path: Path) -> None:
    tracker, clock, feed, rec, states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ), keep_listening=f"{DOOR}=off"
    )
    # Door and shade closed but sound machine off: never starts.
    states.update({**OPEN, HATCH: "idle"})
    await tracker.check_gate()
    assert tracker.store.current is None and feed.opens == 0

    states[HATCH] = "playing"
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    assert feed.opens == 1 and tracker.status == "listening"

    # 7 AM: sound machine off, shade opens on a timer; still listening.
    clock.t = datetime(2026, 12, 9, 7, tzinfo=TZ).timestamp()
    states.update({HATCH: "idle", SHADE: "open"})
    await tracker.check_gate()
    assert tracker.status == "listening" and tracker._listen_task is not None
    clock.t += 3600
    await tracker.check_gate()
    assert tracker.store.current is not None and tracker.status == "listening"
    await push(tracker, feed, clock, [0.8, 0.0])
    assert len(tracker.store.current.coughs) == 1

    # Quick check-in: paused, then carries on with the door closed again.
    states[DOOR] = "on"
    await tracker.check_gate()
    assert tracker.status == "paused"
    clock.t += 120
    states[DOOR] = "off"
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    assert tracker.status == "listening" and feed.opens == 2

    # She's up: door opens; the night ends after the grace.
    states[DOOR] = "on"
    await tracker.check_gate()
    clock.t += 601
    await tracker.check_gate()
    assert tracker.store.current is None
    assert rec.last[LAST_NIGHT_TOPIC]["coughs"] == 1

    # Door closed again in the day without the sound machine: no new session.
    states[DOOR] = "off"
    await tracker.check_gate()
    assert tracker.store.current is None and tracker.status == "idle"


async def test_without_keep_listening_the_whole_gate_is_needed(
    tmp_path: Path,
) -> None:
    tracker, _clock, _feed, _rec, states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ)
    )
    states.update(OPEN)
    await tracker.check_gate()
    states[HATCH] = "idle"
    await tracker.check_gate()
    assert tracker.status == "paused"


async def test_detection_switch_off_ends_now_and_stays_off(tmp_path: Path) -> None:
    tracker, clock, feed, rec, states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ), keep_listening=f"{DOOR}=off"
    )
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    await push(tracker, feed, clock, [0.8, 0.0])
    assert tracker.status == "listening"

    clock.t += 600
    await tracker.set_detection("OFF")
    assert tracker.store.current is None and tracker.status == "idle"
    assert rec.last[T.detection] == b"OFF"
    assert rec.last[LAST_NIGHT_TOPIC]["coughs"] == 1
    clock.t += 60
    await tracker.check_gate()
    assert tracker.store.current is None and feed.opens == 1

    # Survives a restart.
    assert Store(tmp_path / "s.json", 90).detection is False

    await tracker.set_detection("ON")
    await asyncio.sleep(0.01)
    assert rec.last[T.detection] == b"ON"
    assert tracker.status == "listening" and feed.opens == 2


async def test_detection_ignores_junk(tmp_path: Path) -> None:
    tracker, _clock, _feed, rec, _states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ)
    )
    await tracker.set_detection("maybe")
    assert tracker.store.detection is True and T.detection not in rec.last


class StubbornFeed(Feed):
    """Audio that ignores the first cancel, like the stuck stream seen live."""

    def __init__(self, clock: Clock) -> None:
        super().__init__(clock)
        self.ignored = 0

    async def open(self) -> AudioSource:
        self.opens += 1
        feed = self

        async def source() -> AsyncIterator[npt.NDArray[np.float32]]:
            while True:
                try:
                    item = await feed.queue.get()
                except asyncio.CancelledError:
                    if feed.ignored:
                        raise
                    feed.ignored += 1
                    item = await feed.queue.get()
                if isinstance(item, Exception):
                    raise item
                yield np.full(4, item, dtype=np.float32)

        return source


async def test_detection_off_works_even_when_audio_is_stuck(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cough_tracker.app.LISTEN_STOP_TIMEOUT_S", 0.05)
    tracker, clock, _feed, rec, states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ), keep_listening=f"{DOOR}=off"
    )
    feed = StubbornFeed(clock)
    tracker.open_audio = feed.open
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    await push(tracker, feed, clock, [0.8, 0.0])
    stuck = tracker._listen_task
    assert stuck is not None and tracker.status == "listening"

    # Before 0.1.6 this waited forever and froze the switch and the gate.
    clock.t += 600
    await asyncio.wait_for(tracker.set_detection("OFF"), 2)
    assert feed.ignored == 1
    assert tracker.store.current is None and tracker.status == "idle"
    assert rec.last[T.detection] == b"OFF"
    assert rec.last[LAST_NIGHT_TOPIC]["coughs"] == 1

    # The left-behind audio task ends at its next window and counts nothing.
    await feed.queue.put(0.9)
    await asyncio.wait_for(stuck, 1)
    assert tracker.status == "idle" and tracker._listen_task is None

    # The gate keeps working afterwards.
    states[DOOR] = "on"
    await asyncio.wait_for(tracker.check_gate(), 1)
    assert tracker.store.current is None


async def test_closing_gate_with_stuck_audio_still_pauses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("cough_tracker.app.LISTEN_STOP_TIMEOUT_S", 0.05)
    tracker, clock, _feed, _rec, states = make(
        tmp_path, datetime(2026, 12, 8, 19, tzinfo=TZ), keep_listening=f"{DOOR}=off"
    )
    feed = StubbornFeed(clock)
    tracker.open_audio = feed.open
    states.update(OPEN)
    await tracker.check_gate()
    await asyncio.sleep(0.01)
    states[DOOR] = "on"
    await asyncio.wait_for(tracker.check_gate(), 2)
    assert tracker.status == "paused"
    states[DOOR] = "off"
    await asyncio.wait_for(tracker.check_gate(), 2)
    await asyncio.sleep(0.01)
    assert tracker.status == "listening" and feed.opens == 2
