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
    tmp_path: Path, start: datetime
) -> tuple[Tracker, Clock, Feed, Recorder, dict[str, str]]:
    options = parse_options(
        {
            "rooms": [
                {
                    "name": "Room",
                    "gate": f"{DOOR}=off, {SHADE}=closed, {HATCH}=playing",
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
