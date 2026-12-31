"""Real road names and businesses nearby, and matching a road by its sound.

They come from OpenStreetMap (Overpass), once a month, for the area around
home. Only home's rounded coordinates are sent, never anything about a call.
"""

from __future__ import annotations

from collections.abc import Iterable
from difflib import SequenceMatcher
import json
import logging
from pathlib import Path
import re
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)
URL = "https://overpass-api.de/api/interpreter"
RADIUS_METERS = 20000
MAX_AGE = 30 * 86400
AGENT = "FirePages (Home Assistant app)"

_TYPES = {
    **dict.fromkeys(("road", "rd"), "rd"),
    **dict.fromkeys(("street", "st"), "st"),
    **dict.fromkeys(("avenue", "ave", "av"), "ave"),
    **dict.fromkeys(("drive", "dr"), "dr"),
    **dict.fromkeys(("lane", "ln"), "ln"),
    **dict.fromkeys(("court", "ct"), "ct"),
    **dict.fromkeys(("place", "pl"), "pl"),
    **dict.fromkeys(("circle", "cir"), "cir"),
    **dict.fromkeys(("boulevard", "blvd"), "blvd"),
    **dict.fromkeys(("parkway", "pkwy"), "pkwy"),
    **dict.fromkeys(("highway", "hwy"), "hwy"),
    "trail": "trl",
    "terrace": "ter",
    "way": "way",
}
SIDES = {"north", "south", "east", "west", "n", "s", "e", "w"}
ROAD_TYPES = "|".join(_TYPES)
_HOUSE_NUMBER = re.compile(r"^\s*(\d+)\s+")
_ADDRESS = re.compile(
    r"\b\d{1,5}\s+(?:(?:[NSEW]|North|South|East|West)\b\.?\s+)?(?:[A-Z][\w']*\s+){1,3}"
    rf"(?i:{ROAD_TYPES})\b"
)
_ROUTE = r"(?:(?:IL|U\.?S\.?|State|Illinois)\s+)?(?:Route|Rte?\.?|Highway|Hwy\.?)\s+\d+"
_ROAD = rf"(?:[A-Z\d][\w'.]*\s+){{1,4}}(?i:{ROAD_TYPES})\b\.?"
_CROSSING = re.compile(
    rf"({_ROUTE}|{_ROAD})\s*(?:(?:and|&|at|in|/)\s*)?({_ROUTE}|{_ROAD})", re.I
)


def address_from_words(transcript: str) -> str:
    """Return the first thing in a transcript that looks like a street address."""
    return next(iter(addresses_in(transcript)), "")


def addresses_in(transcript: str) -> list[str]:
    """Return everything in a transcript that looks like a street address."""
    return _ADDRESS.findall(transcript)


def crossing(address: str) -> tuple[str, str] | None:
    """'Route 9 E Oak St' -> ('Route 9', 'E Oak St'), where two roads meet.

    The word between them is often lost on the radio.
    """
    street = address.partition(",")[0].strip()
    found = None if _HOUSE_NUMBER.match(street) else _CROSSING.fullmatch(street)
    return (found[1], found[2]) if found else None


def town_name(text: str) -> str:
    """'Mt. Example' and 'MOUNT EXAMPLE' -> 'mount example'."""
    words = re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()
    full = {"mt": "mount", "st": "saint", "ft": "fort"}
    return " ".join(full.get(word, word) for word in words)


def split_road(name: str) -> tuple[str, str]:
    """'East Smyth Road' -> ('smyth', 'rd'): the name proper and its type."""
    words = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    if len(words) > 1 and words[0] in SIDES:
        words = words[1:]
    kind = _TYPES.get(words[-1], "") if len(words) > 1 else ""
    return " ".join(words[:-1] if kind else words), kind


def is_road_type(word: str) -> bool:
    """Whether a word is such as Road, Rd or Ave."""
    return word in _TYPES


def short_type(word: str) -> str:
    """'road' -> 'rd', so both ways to write a type compare equal."""
    return _TYPES.get(word, word)


def sound(name: str) -> str:
    """Reduce a name to roughly how it sounds: Smith, Smyth, Smythe -> smt."""
    text = re.sub(r"[^a-z0-9]", "", name.lower())
    for spelled, said in (
        (r"^kn", "n"),
        (r"^wr", "r"),
        (r"ph", "f"),
        (r"sch|tch|ch", "x"),
        (r"ck", "k"),
        (r"c(?=[eiy])", "s"),
        (r"[cq]", "k"),
        (r"gh(?=t|$)", ""),
        (r"z", "s"),
        (r"v", "f"),
        (r"d", "t"),
    ):
        text = re.sub(spelled, said, text)
    text = text[:1].translate(str.maketrans("eiouy", "aaaaa")) + re.sub(
        r"[aeiouyhw]", "", text[1:]
    )
    return re.sub(r"(.)\1+", r"\1", text)


def match_address(address: str, roads: Iterable[str]) -> str | None:
    """Return the address with its road replaced by the one it sounds like.

    None means leave it: the road exists as heard, nothing sounds like it, or
    two different roads fit equally well. The house number is never changed.
    """
    number = _HOUSE_NUMBER.match(address)
    if number is None:
        return None
    heard, _, rest = address[number.end() :].partition(",")
    name, kind = split_road(heard)
    known = [(road, *split_road(road)) for road in set(roads)]
    if not name or name[0].isdigit() or any(name == other for _, other, _ in known):
        return None
    alike = [
        (kind == other_kind, SequenceMatcher(None, name, other).ratio(), other, road)
        for road, other, other_kind in known
        if other and sound(other) == sound(name)
    ]
    if not alike:
        return None
    best = max(alike)
    tie = any(o[:2] == best[:2] and o[2] != best[2] for o in alike)
    if tie or best[1] < 0.4:
        return None
    return f"{number[1]} {best[3]}" + (f",{rest}" if rest else "")


class Roads:
    """The cached lists of roads and named places around home."""

    def __init__(self, path: Path, url: str = URL) -> None:
        """Use ``path`` as the cache; ``url`` is replaced in tests."""
        self._path = path
        self._url = url

    def _cached(self) -> dict[str, Any]:
        try:
            body = json.loads(self._path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    def names(self) -> list[str]:
        """Road names near home as last downloaded; never waits for the network."""
        return [str(name) for name in self._cached().get("roads", [])]

    def businesses(self) -> list[dict[str, Any]]:
        """Named places near home: name, address, town, lat and lon."""
        return list(self._cached().get("places", []))

    async def refresh(self, home: tuple[float, float]) -> None:
        """Download the names when the list is a month old. Failing keeps it."""
        now = time.time()
        cached = self._cached()
        # A list saved before 0.5.0 has no places.
        if "places" in cached and now - cached.get("saved", 0) < MAX_AGE:
            return
        try:
            roads, places = await self._download(home)
        except (
            aiohttp.ClientError,
            TimeoutError,
            ValueError,
            KeyError,
            TypeError,
        ) as e:
            _LOGGER.warning("Couldn't get nearby road names: %s", type(e).__name__)
            return
        if roads:
            self._path.write_text(
                json.dumps({"saved": now, "roads": roads, "places": places}),
                encoding="utf-8",
            )

    async def _download(
        self, home: tuple[float, float]
    ) -> tuple[list[str], list[dict[str, Any]]]:
        near = f"(around:{RADIUS_METERS},{home[0]:.2f},{home[1]:.2f})"
        query = (
            f"[out:json][timeout:50];way{near}[highway][name];out tags;"
            f'nwr{near}[name]["addr:housenumber"]["addr:street"]["addr:city"];'
            "out tags center;"
        )
        async with (
            aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=60), headers={"User-Agent": AGENT}
            ) as session,
            session.post(self._url, data={"data": query}) as resp,
        ):
            resp.raise_for_status()
            body = await resp.json(content_type=None)
        roads, places = set(), []
        for element in body["elements"]:
            tags = element["tags"]
            if "addr:housenumber" not in tags:
                roads.add(tags["name"])
                continue
            spot = element.get("center", element)
            places.append(
                {
                    "name": tags["name"],
                    "address": f"{tags['addr:housenumber']} {tags['addr:street']}",
                    "town": tags["addr:city"],
                    "lat": spot["lat"],
                    "lon": spot["lon"],
                }
            )
        return sorted(roads), places
