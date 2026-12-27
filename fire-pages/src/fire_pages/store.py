"""Calls on disk: one JSON file and one recording per call, under /data."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import re
from typing import Any

from .calls import CARDS, age_label, room_key, room_label, rooms_from_words

_LOGGER = logging.getLogger(__name__)
KEY = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


@dataclass
class Call:
    """One page and what was made of it."""

    key: str
    paged_at: str
    source: str
    # The department's page count that day, from the alert; 0 when not known.
    page_number: int = 0
    # The key of the call this page repeats.
    repeat_of: str = ""
    # Added from a list after the fact, so it never alerts.
    quiet: bool = False
    status: str = "working"
    error: str = ""
    transcript: str = ""
    # The transcript's pieces (see words.py); empty for calls saved before 0.14.0.
    words: list[dict[str, str]] = field(default_factory=list)
    kind: str = "unknown"
    nature: str = ""
    # What the nature was before the app swapped it for an MPDS card.
    nature_before: str = ""
    # The patient's age in years, or such as "6 months"; "" when not known.
    age: str = ""
    # A medical call's level, Omega to Echo; "" when it wasn't said.
    severity: str = ""
    # Any other call's type: Still, Supervisory or First Alarm; "" when neither.
    alarm_type: str = ""
    # The business, facility or building named in the page.
    business: str = ""
    # The page didn't name it: the app knows it from the address.
    business_known: bool = False
    address: str = ""
    address_sure: bool = False
    # The room, such as "29", or "Apt 4"; "" when none was said.
    room: str = ""
    # What was heard, when the road was matched to a real one nearby.
    address_heard: str = ""
    # Helping another department, and which one when known.
    mutual_aid: bool = False
    aid_to: str = ""
    cross_streets: str = ""
    units: str = ""
    details: str = ""
    unsure: str = ""
    maps_url: str = ""
    latitude: float | None = None
    longitude: float | None = None
    miles: float | None = None
    risk: str = "unknown"
    risk_reason: str = ""
    rule: str = ""
    notified: list[str] = field(default_factory=list)
    # Corrected field -> what the app had before the first correction.
    corrected: dict[str, Any] = field(default_factory=dict)
    # Questions already put to the user (see help.py), answered or not.
    checked: list[str] = field(default_factory=list)
    # Saved on the Correct page, so the app's own doubts are settled.
    reviewed: bool = False

    @property
    def lacks_card(self) -> bool:
        """Whether a medical call has no MPDS card, nor words set by hand."""
        return (
            self.kind == "medical"
            and self.nature not in CARDS.values()
            and not (self.nature and "nature" in self.corrected)
        )

    @property
    def title(self) -> str:
        """Age and MPDS card for a medical call, else the nature."""
        if self.kind == "medical":
            nature = "" if self.lacks_card else self.nature
            parts = (age_label(self.age), nature or "Medical call")
            return ", ".join(filter(None, parts))
        return self.nature

    @property
    def room_label(self) -> str:
        """The room as shown beside the address, unless that already has it."""
        listed = {room_key(room) for room in rooms_from_words(self.address)}
        return "" if room_key(self.room) in listed else room_label(self.room)


class Store:
    """Reads and writes calls."""

    def __init__(self, root: Path) -> None:
        """Use (and create) ``root``, readable only by the app."""
        self.root = root
        # Called after a call is saved or deleted.
        self.on_change: Callable[[], None] = lambda: None
        root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def _path(self, key: str, suffix: str) -> Path:
        if not KEY.match(key):
            raise ValueError("bad call key")
        return self.root / f"{key}{suffix}"

    def save(self, call: Call) -> None:
        """Write a call, replacing the previous version in one step."""
        path = self._path(call.key, ".json")
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(call)), encoding="utf-8")
        temp.replace(path)
        self.on_change()

    def get(self, key: str) -> Call | None:
        """Return one call."""
        path = self._path(key, ".json")
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            known = {f.name for f in fields(Call)}
            return Call(**{k: v for k, v in data.items() if k in known})
        except ValueError, TypeError, AttributeError:
            _LOGGER.warning("Skipped a damaged call file")
            return None

    def all(self) -> list[Call]:
        """Every call, newest first."""
        calls = [self.get(p.stem) for p in self.root.glob("*.json")]
        return sorted(
            (c for c in calls if c is not None), key=lambda c: c.paged_at, reverse=True
        )

    def save_audio(self, key: str, audio: bytes) -> None:
        """Keep the recording so it can be played back."""
        self._path(key, ".mp3").write_bytes(audio)

    def audio(self, key: str) -> Path | None:
        """Return the recording's path, if kept."""
        path = self._path(key, ".mp3")
        return path if path.is_file() else None

    def delete(self, key: str) -> None:
        """Remove a call and its recording."""
        for suffix in (".json", ".mp3"):
            self._path(key, suffix).unlink(missing_ok=True)
        self.on_change()

    def prune_audio(
        self, days: int, now: datetime, wanted: Callable[[Call], bool]
    ) -> int:
        """Delete recordings saved over ``days`` ago; the calls stay.

        The days count from when the app got the recording, so an old page
        added today can still be checked. ``wanted`` calls keep theirs.
        """
        limit = (now - timedelta(days=days)).timestamp()
        removed = 0
        for call in self.all():
            path = self.audio(call.key)
            if path is None or path.stat().st_mtime >= limit or wanted(call):
                continue
            path.unlink()
            removed += 1
        return removed

    def audio_use(self) -> tuple[int, int]:
        """Return how many recordings are kept, and their size in bytes."""
        sizes = [path.stat().st_size for path in self.root.glob("*.mp3")]
        return len(sizes), sum(sizes)
