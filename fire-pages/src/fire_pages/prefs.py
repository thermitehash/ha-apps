"""Settings chosen on the page: how long recordings and "recent" last."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import logging
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)
MAX_DAYS = 365
MAX_MINUTES = 1440


def _whole(value: Any, most: int, unit: str) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= most:
        raise ValueError(f"Choose from 1 to {most} {unit}.")
    return value


@dataclass(frozen=True)
class Prefs:
    """What the user chose."""

    audio_days: int = 7
    # A call counts as recent this long after its first page.
    recent_minutes: int = 120

    def changed(self, body: Any) -> Prefs:
        """Return these with changes; raise ValueError with the reason."""
        if not isinstance(body, dict):
            raise ValueError("Bad request")
        return replace(
            self,
            audio_days=_whole(
                body.get("audio_days", self.audio_days), MAX_DAYS, "days"
            ),
            recent_minutes=_whole(
                body.get("recent_minutes", self.recent_minutes), MAX_MINUTES, "minutes"
            ),
        )


class PrefsFile:
    """The saved settings."""

    def __init__(self, path: Path) -> None:
        """Load ``path``, or start with the defaults."""
        self._path = path
        self.now = Prefs()
        if path.is_file():
            try:
                self.now = Prefs().changed(json.loads(path.read_text()))
            except ValueError as err:
                # Never delete by a number that can't be read.
                self.now = Prefs(audio_days=MAX_DAYS)
                _LOGGER.error("Saved settings can't be read: %s", err)

    def save(self, prefs: Prefs) -> None:
        """Replace the settings."""
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(asdict(prefs)))
        temp.replace(self._path)
        self.now = prefs
