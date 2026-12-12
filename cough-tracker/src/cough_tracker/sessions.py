"""Listening sessions (a night or a nap), their stats, and saved history.

A session starts when the gate opens. While the gate is closed the app
doesn't listen (the session is *paused*); if it stays closed for the grace
period the session ends. Only timestamps of counted coughs are kept, never
audio.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, time, timedelta
import itertools
import json
import logging
import os
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

_LOGGER = logging.getLogger(__name__)
STATE_VERSION = 1
NIGHT = "night"
NAP = "nap"
#: Width of the time slots the live graph draws (``slots`` in a summary).
SLOT_MINUTES = 10


@dataclass(slots=True)
class Session:
    """One listening session."""

    start: float
    kind: str
    coughs: list[float] = field(default_factory=list)
    #: Closed ``[start, end]`` listening spans; ``listening_since`` is the
    #: open one (None while paused).
    spans: list[list[float]] = field(default_factory=list)
    listening_since: float | None = None
    possible: int = 0
    end: float | None = None

    def listen(self, now: float) -> None:
        """Start (or resume) listening."""
        if self.listening_since is None:
            self.listening_since = now

    def pause(self, now: float) -> None:
        """Stop listening (gate closed or app stopping)."""
        if self.listening_since is not None:
            if now > self.listening_since:
                self.spans.append([self.listening_since, now])
            self.listening_since = None

    def all_spans(self, now: float) -> list[tuple[float, float]]:
        """Return listening spans, including the open one up to ``now``."""
        spans = [(a, b) for a, b in self.spans]
        if self.listening_since is not None and now > self.listening_since:
            spans.append((self.listening_since, now))
        return spans


def classify(start: datetime, night_starts: time, night_ends: time) -> str:
    """Night when the local start time falls in [night_starts, night_ends)."""
    t = start.timetz().replace(tzinfo=None)
    if night_starts <= night_ends:
        return NIGHT if night_starts <= t < night_ends else NAP
    return NIGHT if (t >= night_starts or t < night_ends) else NAP


def episodes(coughs: list[float], gap_s: float) -> int:
    """Coughs closer than ``gap_s`` to the previous one are one episode."""
    count = 0
    last: float | None = None
    for t in sorted(coughs):
        if last is None or t - last > gap_s:
            count += 1
        last = t
    return count


def longest_quiet_s(spans: list[tuple[float, float]], coughs: list[float]) -> float:
    """Longest listened stretch with no counted cough (pauses break it)."""
    best = 0.0
    ordered = sorted(coughs)
    for a, b in spans:
        points = [a, *(t for t in ordered if a <= t <= b), b]
        best = max(best, *(q - p for p, q in itertools.pairwise(points)))
    return best


def time_slots(
    session: Session, end: float, tz: ZoneInfo
) -> tuple[datetime, list[int], list[list[str]]]:
    """Coughs per ``SLOT_MINUTES`` from the slot holding the start to ``end``.

    Slots are aligned to the local clock (:00, :10, ...). Also returns the
    gaps between listening spans (paused time) as ISO start/end pairs.
    """
    start_local = datetime.fromtimestamp(session.start, tz)
    first = start_local.replace(
        minute=start_local.minute - start_local.minute % SLOT_MINUTES,
        second=0,
        microsecond=0,
    )
    width = SLOT_MINUTES * 60
    count = max(1, int((end - first.timestamp()) // width) + 1)
    slots = [0] * count
    for t in session.coughs:
        index = int((t - first.timestamp()) // width)
        if 0 <= index < count:
            slots[index] += 1
    spans = sorted(session.all_spans(end))
    gaps = [
        [
            datetime.fromtimestamp(a_end, tz).isoformat(timespec="seconds"),
            datetime.fromtimestamp(b_start, tz).isoformat(timespec="seconds"),
        ]
        for (_, a_end), (b_start, _) in itertools.pairwise(spans)
        if b_start - a_end >= 30
    ]
    return first, slots, gaps


def summarize(
    session: Session, now: float, tz: ZoneInfo, episode_gap_s: float
) -> dict[str, Any]:
    """Stats for a session (open or ended), JSON-ready."""
    end = session.end if session.end is not None else now
    spans = session.all_spans(end)
    listened = sum(b - a for a, b in spans)
    hours = listened / 3600
    start_local = datetime.fromtimestamp(session.start, tz)
    hourly: dict[str, int] = {}
    # One bucket per local clock hour from start to end, zeros included.
    cursor = start_local.replace(minute=0, second=0, microsecond=0)
    end_local = datetime.fromtimestamp(end, tz)
    while cursor <= end_local:
        hourly[cursor.strftime("%H:00")] = 0
        cursor += timedelta(hours=1)
    for t in session.coughs:
        key = datetime.fromtimestamp(t, tz).strftime("%H:00")
        hourly[key] = hourly.get(key, 0) + 1
    slot_start, slots, gaps = time_slots(session, end, tz)
    return {
        "kind": session.kind,
        # The evening's date for a night (a night that starts after midnight
        # still belongs to the evening before).
        "date": (
            start_local.date()
            - timedelta(
                days=1 if session.kind == NIGHT and start_local.hour < 12 else 0
            )
        ).isoformat(),
        "start": start_local.isoformat(timespec="seconds"),
        "end": (
            datetime.fromtimestamp(session.end, tz).isoformat(timespec="seconds")
            if session.end is not None
            else None
        ),
        "coughs": len(session.coughs),
        "episodes": episodes(session.coughs, episode_gap_s),
        "coughs_per_hour": round(len(session.coughs) / hours, 1) if hours else 0.0,
        "listening_minutes": round(listened / 60),
        "longest_quiet_minutes": round(longest_quiet_s(spans, session.coughs) / 60),
        "possible_coughs": session.possible,
        "last_cough": (
            datetime.fromtimestamp(max(session.coughs), tz).isoformat(
                timespec="seconds"
            )
            if session.coughs
            else None
        ),
        "hourly": [[hour, n] for hour, n in hourly.items()],
        "slot_minutes": SLOT_MINUTES,
        "slot_start": slot_start.isoformat(timespec="seconds"),
        "slots": slots,
        "gaps": gaps,
        "updated": datetime.fromtimestamp(end, tz).isoformat(timespec="seconds"),
    }


class Store:
    """The current session plus summaries of finished ones, saved to disk."""

    def __init__(self, path: Path, keep_days: int) -> None:
        """Load ``path`` if it exists."""
        self.path = path
        self.keep_days = keep_days
        self.current: Session | None = None
        self.history: list[dict[str, Any]] = []
        #: The room's on/off switch; off never listens, whatever the gate.
        self.detection = True
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text())
            current = data.get("current")
            self.current = Session(**current) if current else None
            self.history = list(data.get("history", []))
            self.detection = bool(data.get("detection", True))
        except (OSError, ValueError, TypeError) as err:
            _LOGGER.warning("Couldn't read saved sessions (%s); starting fresh", err)
            self.current, self.history = None, []

    def recover(self, saved_at: float | None = None) -> None:
        """After a restart, close the listening span that was open.

        The app may have stopped any time after the last save, so the span is
        closed at the last save time, not now.
        """
        if self.current and self.current.listening_since is not None:
            when = saved_at or self.path.stat().st_mtime
            self.current.pause(max(when, self.current.listening_since))

    def save(self) -> None:
        """Write atomically."""
        data = {
            "version": STATE_VERSION,
            "current": asdict(self.current) if self.current else None,
            "history": self.history,
            "detection": self.detection,
        }
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, separators=(",", ":")))
        os.replace(tmp, self.path)

    def finish(
        self, now: float, tz: ZoneInfo, episode_gap_s: float
    ) -> dict[str, Any] | None:
        """End the current session; returns its summary (also kept)."""
        session = self.current
        if session is None:
            return None
        session.pause(now)
        session.end = max(
            (b for _, b in session.spans), default=session.start
        )  # the end is when listening last stopped, not when the grace ran out
        summary = summarize(session, now, tz, episode_gap_s)
        self.current = None
        if summary["listening_minutes"] >= 1:
            self.history.append(summary)
        cutoff = (datetime.now(tz) - timedelta(days=self.keep_days)).date().isoformat()
        self.history = [h for h in self.history if h["date"] >= cutoff]
        return summary

    def latest(self, kind: str) -> dict[str, Any] | None:
        """Most recent finished session of ``kind``."""
        return next((h for h in reversed(self.history) if h["kind"] == kind), None)

    def recent(self, kind: str, count: int) -> list[dict[str, Any]]:
        """Short per-session rows for the last ``count`` sessions of ``kind``."""
        rows = [h for h in self.history if h["kind"] == kind][-count:]
        return [
            {
                "date": h["date"],
                "coughs": h["coughs"],
                "episodes": h["episodes"],
                "coughs_per_hour": h["coughs_per_hour"],
                "longest_quiet_minutes": h["longest_quiet_minutes"],
                "listening_minutes": h["listening_minutes"],
            }
            for h in rows
        ]
