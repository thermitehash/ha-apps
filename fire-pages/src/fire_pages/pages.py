"""Page numbers and repeats: which pages are missing, which belong together."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from .calls import room_key, rooms_from_words
from .roads import SIDES, split_road
from .store import Call

# A page for the same address and kind of call this close in time is a repeat.
REPEAT_WITHIN = timedelta(hours=1)


def missing_pages(calls: Iterable[Call]) -> dict[str, dict[str, Any]]:
    """Return, per day with a gap, the highest number and those not in the app.

    ``unnumbered`` counts that day's pages without a number: any of them may be
    one of the missing ones. Pages after the highest number can't be known.
    """
    days: dict[str, list[int]] = defaultdict(list)
    for call in calls:
        days[call.paged_at[:10]].append(call.page_number)
    gaps = {}
    for day, numbers in days.items():
        latest = max(numbers)
        missing = sorted(set(range(1, latest)) - set(numbers))
        if missing:
            gaps[day] = {
                "latest": latest,
                "missing": missing,
                "unnumbered": numbers.count(0),
            }
    return gaps


def place_key(address: str) -> tuple[str, str, str, str]:
    """'12 N Example St' -> ('12', 'example', 'n', 'st')."""
    street = address.split(",", maxsplit=1)[0].lower().split()
    number = street.pop(0) if street and street[0][0].isdigit() else ""
    if not street:
        return number, "", "", ""
    name, kind = split_road(" ".join(street))
    side = street[0][0] if len(street) > 1 and street[0] in SIDES else ""
    return number, name, side, kind


def _same_place(one: str, other: str) -> bool:
    """Whether two addresses are one place; a side or type left out still fits."""
    first, second = place_key(one), place_key(other)
    if not first[1] or first[:2] != second[:2]:
        return False
    return all(a == b or not (a and b) for a, b in zip(first, second, strict=True))


def _rooms(call: Call) -> set[str]:
    if call.room:
        return {room_key(call.room)}
    said = f"{call.address} {call.details} {call.transcript}"
    return {room_key(room) for room in rooms_from_words(said)}


def _same_room(one: Call, other: Call) -> bool:
    """Two rooms of one building are two calls; a room left out still fits."""
    first, second = _rooms(one), _rooms(other)
    return not first or not second or bool(first & second)


def find_repeat(call: Call, others: Iterable[Call]) -> str:
    """Return the key of the call this page repeats, or "".

    Only the same address and kind count. A page that merely might be a repeat
    stays a call of its own, so a second emergency is never folded away.
    """
    at = datetime.fromisoformat(call.paged_at)
    near = [
        (abs(datetime.fromisoformat(other.paged_at) - at), other.key)
        for other in others
        if other.key != call.key
        and not other.repeat_of
        and other.status == "done"
        and other.kind == call.kind != "unknown"
        and _same_place(call.address, other.address)
        and _same_room(call, other)
    ]
    gap, key = min(near, default=(REPEAT_WITHIN, ""))
    return key if gap <= REPEAT_WITHIN else ""
