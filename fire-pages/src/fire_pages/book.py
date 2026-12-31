"""Places the app knows: those in past calls, and named ones on OpenStreetMap."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
import re

from .calls import without_room
from .pages import place_key
from .roads import town_name
from .store import Call

type Key = tuple[str, ...]


@dataclass(frozen=True)
class Place:
    """An address, the business there if any, and where it is if known."""

    address: str
    name: str = ""
    point: tuple[float, float] | None = None
    # The point was set on the map by hand, so it beats the address lookup.
    by_hand: bool = False
    calls: int = 0


def same_town(one: str, other: str) -> bool:
    """'Mt. Example' and 'Mount Example' are one town."""
    return town_name(one) == town_name(other)


def address_key(address: str, area: str) -> Key | None:
    """Return the same key for one address written two ways, else None.

    A side, type or town that differs, or that only one of them has, makes it
    another address: a wrong match would put a call in the wrong place.
    """
    street, _, town = without_room(address).partition(",")
    number, name, side, kind = place_key(street)
    if not number or not name:
        return None
    home = area.partition(",")[0]
    town = town.strip(" ,").partition(",")[0] or home
    return number, name, side, kind, town_name(town)


def same_address(one: str, other: str, area: str) -> bool:
    """Whether two addresses agree; a side or type left out still fits."""
    first, second = address_key(one, area), address_key(other, area)
    if first is None or second is None:
        return False
    number, name, side, kind, town = first
    other_number, other_name, other_side, other_kind, other_town = second
    return (number, name, town) == (other_number, other_name, other_town) and all(
        a == b or not (a and b) for a, b in ((side, other_side), (kind, other_kind))
    )


def _words(name: str) -> tuple[str, ...]:
    words = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    return tuple(words[1:] if words[:1] == ["the"] else words)


def _names_here(one: str, other: str) -> bool:
    """Whether two names at one address are one business.

    The address already agrees, so "The Lodge" is "Lodge Senior Living".
    """
    first, second = set(_words(one)), set(_words(other))
    return bool(first) and bool(second) and (first <= second or second <= first)


def _same_name(one: str, other: str) -> bool:
    """Whether two names are one business; a longer official name still fits."""
    short, long = sorted((_words(one), _words(other)), key=len)
    if len(short) < 2:
        return bool(short) and short == long
    return any(
        long[i : i + len(short)] == short for i in range(len(long) - len(short) + 1)
    )


def _one_business(names: list[str]) -> bool:
    return all(_names_here(one, other) for one in names for other in names)


class Book:
    """Known places, the most called first and the map's own last."""

    def __init__(self, calls: Iterable[Call], listed: Iterable[Place], area: str):
        """Take calls, newest first. Only addresses nobody doubts count."""
        self._area = area
        found: dict[tuple[Key, tuple[str, ...]], Place] = {}
        points: dict[Key, Place] = {}
        typed: dict[Key, list[str]] = {}
        heard: dict[Key, list[str]] = {}
        on_map: dict[Key, list[str]] = {}
        for call in calls:
            key = address_key(call.address, area)
            if key is None or not call.address_sure or call.status != "done":
                continue
            entry = (key, _words(call.business))
            place = found.get(entry) or Place(call.address, call.business)
            found[entry] = replace(place, calls=place.calls + 1)
            # A name the app filled in is no evidence for itself.
            if call.business and not call.business_known:
                said = typed if "business" in call.corrected else heard
                said.setdefault(key, []).append(call.business)
            if call.latitude is not None and call.longitude is not None:
                by_hand = "point" in call.corrected
                if key not in points or (by_hand and not points[key].by_hand):
                    points[key] = Place(
                        call.address,
                        point=(call.latitude, call.longitude),
                        by_hand=by_hand,
                    )
        for place in listed:
            key = address_key(place.address, area)
            if key is not None:
                found.setdefault((key, _words(place.name)), place)
                if place.name:
                    on_map.setdefault(key, []).append(place.name)
                if place.point:
                    points.setdefault(key, place)
        named = {key for key, name in found if name}
        self.places = sorted(
            (p for (key, name), p in found.items() if name or key not in named),
            key=lambda place: -place.calls,
        )
        self._points = points
        self._names = typed, heard, on_map

    def at(self, address: str) -> Place | None:
        """Return the known place on the map with this address."""
        key = address_key(address, self._area)
        return self._points.get(key) if key else None

    def business_at(self, address: str) -> str:
        """Return the business at this address, if there is just one.

        A name that was typed wins, then one heard on a page, then the map's.
        """
        key = address_key(address, self._area)
        if key is None:
            return ""
        typed, heard, on_map = (names.get(key, []) for names in self._names)
        if not _one_business(on_map):
            return ""
        names = typed or [*heard, *on_map]
        return names[0] if names and _one_business(names) else ""

    def address_of(self, business: str) -> str:
        """Return the address of this business, if there is just one."""
        found = {
            address_key(p.address, self._area): p.address
            for p in self.places
            if p.name and business and _same_name(p.name, business)
        }
        return found.popitem()[1] if len(found) == 1 else ""

    def same(self, one: str, other: str) -> bool:
        """Whether two addresses agree; a side or type left out still fits."""
        return same_address(one, other, self._area)
