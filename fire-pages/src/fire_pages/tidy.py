"""Writing an address the way address lists do: '12 n example street' -> '12 N Example St'."""

from __future__ import annotations

from collections.abc import Iterable
import re

from .calls import without_room
from .pages import place_key
from .roads import SIDES, crossing, is_road_type, split_road

# A listed road: its name, side and type, in small letters.
type Road = tuple[str, str, str]
_ALWAYS_CAPITAL = {"us", "il"}


def spellings(roads: Iterable[str]) -> dict[str, str]:
    """{'mcexample': 'McExample'}: how the map writes each road's name."""
    return {split_road(road)[0]: _name(road.split()) for road in roads}


def tidied(address: str, listed: Road | None, known: dict[str, str]) -> str:
    """Return a matched address in its proper form.

    ``listed`` is the road that an address list has for it. Without one, only
    capitals and the way the type is written change, never the name.
    """
    if without_room(address) != address.strip(" ,"):
        return address  # There is no place for a room in the proper form.
    street, *rest = address.split(",")
    # 'N. Oak St.' -> 'N Oak St.'
    street = re.sub(r"^(\s*\S+\s+[NSEW])\.(?=\s)", r"\1", street, flags=re.I)
    number, name, side, kind = place_key(street)
    if number and name:
        words = street.split()[1:]
        new, new_side, new_kind = listed or (name, side, kind)
        if new in known:
            written = known[new]
        elif new == name and _has_capitals(said := _name(words)):
            written = said
        else:
            written = _capitals(new)
        road = (new_side or side).capitalize(), written, (new_kind or kind).capitalize()
        street = " ".join(part for part in (street.split()[0].upper(), *road) if part)
    elif crossing(street) and not _has_capitals(street.replace(" and ", " ")):
        street = _capitals(street).replace(" And ", " and ")
    return ", ".join((street.strip(), *(_town(part) for part in rest if part.strip())))


def _name(words: list[str]) -> str:
    """Return a road's name as written, without its side and type."""
    if len(words) > 1 and words[0].lower().strip(".") in SIDES:
        words = words[1:]
    if len(words) > 1 and is_road_type(words[-1].lower().strip(".")):
        words = words[:-1]
    return " ".join(words)


def _has_capitals(text: str) -> bool:
    """Whether every word starts with a capital, but not all of it is capitals."""
    return not (text.isupper() and len(text) > 2) and all(
        word[0].isupper() or not word[0].isalpha() for word in text.split()
    )


def _capitals(text: str) -> str:
    return " ".join(
        word.upper() if word.lower() in _ALWAYS_CAPITAL else word.capitalize()
        for word in text.split()
    )


def _town(text: str) -> str:
    text = text.strip()
    if len(text) == 2:
        return text.upper()
    return text.title() if text.islower() or text.isupper() else text
