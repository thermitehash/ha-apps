"""Earlier calls to the same address, and whether it may be the same patient."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta

from .book import Key, address_key, same_address
from .calls import is_medical, room_key, sex_from_words
from .store import Call

RECENT = timedelta(days=365)
# Ages are heard over a radio, and people have birthdays between calls.
AGE_SLACK = 2


def _years(call: Call) -> float | None:
    """Return the age in years; a baby's months, weeks or days count as 0."""
    if not call.age:
        return None
    return int(call.age) if call.age.isdigit() else 0


def _could_be_one_person(call: Call, earlier: Call, apart: timedelta) -> bool:
    """Whether age and sex allow it. What wasn't said doesn't speak against it."""
    now, then = _years(call), _years(earlier)
    if now is not None and then is not None:
        grown = then + apart.days / 365.25
        if abs(now - grown) > AGE_SLACK:
            return False
    sexes = {sex_from_words(call.transcript), sex_from_words(earlier.transcript)}
    return sexes != {"female", "male"}


class History:
    """Calls by address. A repeat page is part of its call, not an earlier one."""

    def __init__(self, calls: Iterable[Call], area: str) -> None:
        """Take every call."""
        self._area = area
        self._places: dict[Key, list[Call]] = defaultdict(list)
        for call in calls:
            if call.status == "done" and not call.repeat_of:
                self._places[self._key(call)].append(call)
        self._places.pop((), None)

    def _key(self, call: Call) -> Key:
        key = address_key(call.address, self._area)
        # The side and type of a street are often left out.
        return (key[0], key[1], key[4]) if key else ()

    def earlier(self, call: Call) -> list[Call]:
        """Return this address's other calls from the year before, newest first."""
        at = datetime.fromisoformat(call.paged_at)
        found = [
            other
            for other in self._places.get(self._key(call), ())
            if other.key not in (call.key, call.repeat_of)
            and timedelta(0) < at - datetime.fromisoformat(other.paged_at) <= RECENT
            and same_address(call.address, other.address, self._area)
        ]
        return sorted(found, key=lambda other: other.paged_at, reverse=True)

    def same_patient(self, call: Call) -> list[Call]:
        """Return the earlier medical calls that may be for the same patient.

        They share the address and the room, and age and sex don't rule it out.
        Rooms change hands and get misheard, so this is only ever "possible".
        """
        room = room_key(call.room)
        if not room or not is_medical(call.kind):
            return []
        at = datetime.fromisoformat(call.paged_at)
        return [
            other
            for other in self.earlier(call)
            if is_medical(other.kind)
            and room_key(other.room) == room
            and _could_be_one_person(
                call, other, at - datetime.fromisoformat(other.paged_at)
            )
        ]
