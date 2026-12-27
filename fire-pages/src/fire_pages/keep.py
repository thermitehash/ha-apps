"""How long recordings are kept, chosen on the page."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)
DEFAULT_DAYS = 7
MAX_DAYS = 365


def parse_days(value: Any) -> int:
    """Check a number of days; raise ValueError with the reason."""
    if (
        not isinstance(value, int)
        or isinstance(value, bool)
        or not 1 <= value <= MAX_DAYS
    ):
        raise ValueError(f"Choose from 1 to {MAX_DAYS} days.")
    return value


class Keep:
    """The saved number of days."""

    def __init__(self, path: Path) -> None:
        """Load ``path``, or start with the default."""
        self._path = path
        self.days = DEFAULT_DAYS
        if path.is_file():
            try:
                self.days = parse_days(json.loads(path.read_text())["audio_days"])
            except (ValueError, KeyError, TypeError) as err:
                # Never delete by a number that can't be read.
                self.days = MAX_DAYS
                _LOGGER.error("Saved settings can't be read: %s", err)

    def save(self, days: int) -> None:
        """Replace the number of days."""
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps({"audio_days": days}))
        temp.replace(self._path)
        self.days = days
