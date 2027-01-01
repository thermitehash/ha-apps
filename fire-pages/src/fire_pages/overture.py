"""Every house number and business near home, from the open Overture maps.

The Census lookup only knows ranges of numbers along a street, and misses some
streets. Overture's address list, which in the US comes from the National
Address Database, has the buildings themselves. Its files cover the whole
world, so only the pieces around home are read, once a month. That shows the
file server roughly where home is, never anything about a call.

Reading a file takes memory that Python doesn't give back, so each one is read
by a short process of its own: ``python -m fire_pages.overture``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import closing
import io
import json
import logging
from math import cos, radians
import os
from pathlib import Path
import re
import sqlite3
import sys
import time
from typing import Any
from urllib.parse import quote
import urllib.request

import aiohttp

from .calls import miles, without_room
from .pages import place_key
from .roads import AGENT, RADIUS_METERS, sound, town_name

_LOGGER = logging.getLogger(__name__)
URL = "https://overturemaps-us-west-2.s3.amazonaws.com"
MAX_AGE = 30 * 86400
RETRY_AFTER = 86400
# One building can be listed once per unit; farther apart is another place.
ONE_PLACE_MILES = 0.2
# How far a road is followed past the last house that is listed in town.
OVER_THE_LINE_MILES = 1
# House numbers this close may be next door.
NEXT_DOOR = 100
# Overture's own estimate that a business exists.
MIN_CONFIDENCE = 0.6
# Reading takes about 110 MB for a few minutes. Below this, wait for an hour.
MIN_FREE_KB = 300_000
COLUMNS = {
    "address": ["number", "street", "postal_city", "address_levels.list.element.value"],
    "place": [
        "names.primary",
        "addresses.list.element.freeform",
        "addresses.list.element.locality",
        "confidence",
    ],
}
FOLDERS = {
    "address": "theme=addresses/type=address/",
    "place": "theme=places/type=place/",
}
type Box = tuple[float, float, float, float]
type Point = tuple[float, float]


def box_around(home: Point) -> Box:
    """South, west, north and east of the area around home."""
    up = RADIUS_METERS / 111_195
    across = up / cos(radians(home[0]))
    return home[0] - up, home[1] - across, home[0] + up, home[1] + across


class _Remote(io.RawIOBase):
    """A file on the web that is read piece by piece."""

    def __init__(self, url: str) -> None:
        self._url = url
        self._at = 0
        head = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(head, timeout=30) as resp:
            self._size = int(resp.headers["Content-Length"])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self._at

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        start = {io.SEEK_SET: 0, io.SEEK_CUR: self._at, io.SEEK_END: self._size}
        self._at = start[whence] + offset
        return self._at

    def read(self, size: int = -1) -> bytes:
        end = self._size if size < 0 else min(self._at + size, self._size)
        if end <= self._at:
            return b""
        part = urllib.request.Request(
            self._url, headers={"Range": f"bytes={self._at}-{end - 1}"}
        )
        with urllib.request.urlopen(part, timeout=60) as resp:
            data: bytes = resp.read()
        if len(data) != end - self._at:
            raise OSError("The file server sent the wrong piece")
        self._at = end
        return data


def read_file(url: str, kind: str, box: Box) -> Iterable[list[Any]]:
    """Yield the rows of one file that lie inside the box."""
    import pyarrow as pa  # noqa: PLC0415 - only the short process pays for it
    import pyarrow.parquet as pq  # noqa: PLC0415

    pa.set_cpu_count(1)
    south, west, north, east = box
    file = pq.ParquetFile(_Remote(url), pre_buffer=False)
    meta = file.metadata
    index = {meta.schema.column(i).path: i for i in range(meta.num_columns)}
    for number in range(meta.num_row_groups):
        group = meta.row_group(number)
        x0, x1, y0, y1 = (
            group.column(index[f"bbox.{side}"]).statistics
            for side in ("xmin", "xmax", "ymin", "ymax")
        )
        if x0.min > east or x1.max < west or y0.min > north or y1.max < south:
            continue
        for batch in file.iter_batches(
            batch_size=2000,
            row_groups=[number],
            columns=[*COLUMNS[kind], "bbox.xmin", "bbox.ymin"],
            use_threads=False,
        ):
            for row in batch.to_pylist():
                lat, lon = row["bbox"]["ymin"], row["bbox"]["xmin"]
                if south <= lat <= north and west <= lon <= east:
                    found = _address(row) if kind == "address" else _place(row)
                    if found:
                        yield [*found, round(lat, 6), round(lon, 6)]


def _address(row: dict[str, Any]) -> list[Any] | None:
    """Return the street address and the towns it can be given with."""
    if not row["number"] or not row["street"]:
        return None
    # The levels go from state to town; the state alone says nothing.
    levels = [level["value"] for level in row["address_levels"] or []]
    towns = {t for t in (row["postal_city"], *levels[1:]) if t}
    return [f"{row['number']} {row['street']}", sorted(towns)]


def _place(row: dict[str, Any]) -> list[Any] | None:
    """Return the business, its street address and its town."""
    name = (row["names"] or {}).get("primary")
    where = (row["addresses"] or [{}])[0]
    street, town = where.get("freeform"), where.get("locality")
    if not (name and street and town and street[0].isdigit()):
        return None
    if (row["confidence"] or 0) < MIN_CONFIDENCE:
        return None
    return [name, street, town]


class Addresses:
    """The saved list of addresses and businesses around home."""

    def __init__(self, path: Path, url: str = URL) -> None:
        """Use ``path`` as the list; ``url`` is replaced in tests."""
        self._path = path
        self._url = url
        self._tried = 0.0

    def _ask(self, query: str, values: tuple[Any, ...] = ()) -> list[Any]:
        if not self._path.is_file():
            return []
        try:
            with closing(sqlite3.connect(self._path)) as db:
                return db.execute(query, values).fetchall()
        except sqlite3.Error:
            _LOGGER.warning("The saved address list couldn't be read")
            return []

    def find(self, address: str, area: str) -> Point | None:
        """Return the one place this address can be, or None.

        A side or type left out on either side still fits, as long as all that
        fits is one place. The number, name and town must be the same.
        """
        number, name, side, kind, town = _parts(address, area)
        if not number or not name:
            return None
        rows = self._ask(
            "SELECT side, kind, lat, lon FROM address"
            " WHERE number = ? AND name = ? AND town = ?",
            (number, name, town),
        )
        return _one(_fitting(rows, side, kind))

    def over_the_line(self, address: str, area: str) -> tuple[Point, str] | None:
        """Return the place and town of a home-town address listed next door.

        Lists go by post office, so a road can change towns halfway through the
        department's own area. The road must run on from houses in town: a road
        that only has the same name is another place.
        """
        number, name, side, kind, town = _parts(address, area)
        if not number or not name or town != town_name(area.partition(",")[0]):
            return None
        rows = self._ask(
            "SELECT side, kind, lat, lon, number, town FROM address WHERE name = ?",
            (name,),
        )
        there = [row for row in rows if row[4] == number]
        if any(row[5] == town for row in there):
            return None
        there = _fitting(there, side, kind)
        point = _one(there)
        if point is None or not any(
            row[5] == town
            and row[1] == there[0][1]
            and miles(point, (row[2], row[3])) <= OVER_THE_LINE_MILES
            for row in rows
        ):
            return None
        return point, min(row[5] for row in there)

    def listed(
        self, address: str, area: str, point: Point
    ) -> tuple[str, str, str] | None:
        """Return the name, side and type of the road that is listed for an address.

        ``point`` is where the address was found. Only a listed address right
        there counts, so a name that is spelled another way is the same road.
        """
        number, name, side, kind, _ = _parts(address, area)
        if not number or not name:
            return None
        rows = [
            tuple(road)
            for *road, lat, lon in self._ask(
                "SELECT side, kind, name, lat, lon FROM address WHERE number = ?",
                (number,),
            )
            if miles(point, (lat, lon)) <= ONE_PLACE_MILES
        ]
        alike = [row for row in rows if row[2] == name] or [
            row for row in rows if sound(name) and sound(row[2]) == sound(name)
        ]
        found = set(_fitting(alike, side, kind))
        if len(found) != 1:
            return None
        [(side, kind, name)] = found
        return name, side, kind

    def near(self, address: str, area: str) -> list[tuple[str, Point, bool]]:
        """Return the closest matches, the best first: address, place, same number.

        First this number on a road of that name or sound, on any side and in
        any town, then the nearest numbers on the road itself.
        """
        number, name, _, _, town = _parts(address, area)
        if not number or not name:
            return []
        names = [
            other
            for (other,) in self._ask("SELECT DISTINCT name FROM address")
            if other == name or (sound(name) and sound(other) == sound(name))
        ]
        rows = self._ask(
            "SELECT number, name, side, kind, town, lat, lon FROM address"
            f" WHERE name IN ({','.join('?' * len(names))})",
            tuple(names),
        )
        home, _, state = area.partition(",")
        places: dict[tuple[str, ...], list[Point]] = {}
        for *key, lat, lon in rows:
            places.setdefault(tuple(key), []).append((lat, lon))
        ranked = []
        for key, points in places.items():
            other = key[0]
            same = other == number
            apart = abs(_digits(other) - _digits(number))
            point = _middle(points)
            if point is None or not (same or (key[1] == name and apart <= NEXT_DOOR)):
                continue
            rank = (not same, key[1] != name, key[4] != town, apart)
            ranked.append((rank, _written(key, home, state), point, same))
        found: dict[Point, tuple[str, Point, bool]] = {}
        # One building is listed under its post office and its township.
        for _, text, point, same in sorted(ranked):
            found.setdefault(point, (text, point, same))
        return list(found.values())

    def numbered(self, numbers: list[str], area: str) -> list[str]:
        """Return every address nearby with one of these house numbers."""
        home, _, state = area.partition(",")
        rows = self._ask(
            "SELECT DISTINCT number, name, side, kind, town FROM address"
            f" WHERE number IN ({','.join('?' * len(numbers))})",
            tuple(numbers),
        )
        return sorted({_written(tuple(row), home, state) for row in rows})

    def businesses(self) -> list[dict[str, Any]]:
        """Named places near home: name, address, town, lat and lon if known."""
        return [
            {"name": name, "address": address, "town": town, "lat": lat, "lon": lon}
            for name, address, town, lat, lon in self._ask(
                "SELECT name, address, town, lat, lon FROM place"
            )
        ]

    def _fresh(self, box: Box) -> bool:
        for saved, area in self._ask("SELECT saved, area FROM list"):
            return bool(time.time() - saved < MAX_AGE and area == json.dumps(box))
        return False

    async def refresh(self, home: Point) -> bool:
        """Download the list when it is a month old. Failing keeps the old one."""
        box = box_around((round(home[0], 2), round(home[1], 2)))
        now = time.time()
        if self._fresh(box) or now - self._tried < RETRY_AFTER:
            return False
        if _free_kb() < MIN_FREE_KB:
            _LOGGER.warning("Too little free memory to read the address list now")
            return False
        self._tried = now
        try:
            addresses = [row async for row in self._read("address", box)]
            places = [row async for row in self._read("place", box)]
        except (aiohttp.ClientError, OSError, ValueError) as err:
            _LOGGER.warning("Couldn't get nearby addresses: %s", type(err).__name__)
            return False
        if not addresses:
            _LOGGER.warning("The address list has nothing around home")
            return False
        await asyncio.to_thread(self._save, box, addresses, places)
        _LOGGER.info("Saved %d addresses, %d businesses", len(addresses), len(places))
        return True

    async def _read(self, kind: str, box: Box) -> AsyncIterator[list[Any]]:
        for key in await self._files(kind):
            for tries_left in (2, 1, 0):
                code, out = await _run(f"{self._url}/{quote(key)}", kind, box)
                if code == 0:
                    break
                if not tries_left:
                    raise OSError("a file couldn't be read")
            for line in out.splitlines():
                yield json.loads(line)

    async def _files(self, kind: str) -> list[str]:
        """Return the names of the newest release's files."""
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=60),
            headers={"User-Agent": AGENT},
            trust_env=True,
        ) as session:

            async def names(tag: str, **params: str) -> list[str]:
                async with session.get(f"{self._url}/", params=params) as resp:
                    resp.raise_for_status()
                    return re.findall(rf"<{tag}>([^<]+)</{tag}>", await resp.text())

            found = await names("Prefix", prefix="release/", delimiter="/")
            releases = [name for name in found if name != "release/"]
            if not releases:
                raise ValueError("no release")
            keys = await names("Key", prefix=max(releases) + FOLDERS[kind])
        if not keys:
            raise ValueError("no files")
        return keys

    def _save(self, box: Box, addresses: list[Any], places: list[Any]) -> None:
        """Write the list beside the old one, then swap them."""
        rows = {
            (*place_key(street), town_name(town), lat, lon)
            for street, towns, lat, lon in addresses
            for town in towns
        }
        temp = self._path.with_suffix(".tmp")
        temp.unlink(missing_ok=True)
        with closing(sqlite3.connect(temp)) as db, db:
            db.execute("CREATE TABLE list (saved, area)")
            db.execute(
                "CREATE TABLE address (number, name, side, kind, town, lat, lon)"
            )
            db.execute("CREATE TABLE place (name, address, town, lat, lon)")
            db.execute("INSERT INTO list VALUES (?, ?)", (time.time(), json.dumps(box)))
            db.executemany("INSERT INTO address VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
            db.execute("CREATE INDEX street ON address (number, name)")
        # A business is sometimes pinned streets away from its own address, so
        # its spot comes from the address list or not at all.
        fresh = Addresses(temp)
        spots = [fresh.find(street, town) for _, street, town, *_ in places]
        with closing(sqlite3.connect(temp)) as db, db:
            db.executemany(
                "INSERT INTO place VALUES (?, ?, ?, ?, ?)",
                [
                    (*place[:3], *(spot or (None, None)))
                    for place, spot in zip(places, spots, strict=True)
                ],
            )
        temp.replace(self._path)


async def _run(url: str, kind: str, box: Box) -> tuple[int | None, bytes]:
    """Read one file in a process of its own; return its exit code and rows."""
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "fire_pages.overture",
        url,
        kind,
        json.dumps(box),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=os.environ
        | {"ARROW_DEFAULT_MEMORY_POOL": "system", "MALLOC_ARENA_MAX": "1"},
    )
    try:
        async with asyncio.timeout(600):
            out, _ = await process.communicate()
    finally:
        if process.returncode is None:
            process.kill()
    return process.returncode, out


def _parts(address: str, area: str) -> tuple[str, str, str, str, str]:
    """Return number, name, side, type and town; without a town it's home's."""
    street, _, town = without_room(address).partition(",")
    town = town.strip(" ,").partition(",")[0] or area.partition(",")[0]
    return *place_key(street), town_name(town)


def _fitting(rows: list[Any], side: str, kind: str) -> list[Any]:
    """Keep rows with this side and type, or that say nothing against them."""
    for at, said in enumerate((side, kind)):
        exact = [row for row in rows if row[at] == said]
        rows = exact or [row for row in rows if not said or not row[at]]
    return rows


def _one(rows: list[Any]) -> Point | None:
    """Return where these rows are, if they are one place."""
    # 7 North and 7 South Example St are two places, however close.
    if len({row[:2] for row in rows}) != 1:
        return None
    return _middle([(row[2], row[3]) for row in rows])


def _digits(number: str) -> int:
    found = re.match(r"\d+", number)
    return int(found[0]) if found else 0


def _written(key: tuple[str, ...], home: str, state: str) -> str:
    """Write a listed address out, with its town when that isn't home's."""
    number, name, side, kind, town = key
    road = " ".join(word.capitalize() for word in (side, *name.split(), kind) if word)
    if town == town_name(home):
        return f"{number} {road}"
    return f"{number} {road}, {town.title()},{state}"


def _middle(points: list[Point]) -> Point | None:
    """Return the middle of points that are all one place, else None."""
    lats, lons = zip(*points, strict=True)
    if miles((min(lats), min(lons)), (max(lats), max(lons))) > ONE_PLACE_MILES:
        return None
    return (
        round((min(lats) + max(lats)) / 2, 6),
        round((min(lons) + max(lons)) / 2, 6),
    )


def _free_kb() -> int:
    """Memory that is free to use, in kB."""
    try:
        info = Path("/proc/meminfo").read_text(encoding="ascii")
    except OSError:
        return MIN_FREE_KB
    found = re.search(r"MemAvailable:\s+(\d+)", info)
    return int(found[1]) if found else MIN_FREE_KB


def main() -> None:
    """Print one file's rows, each as a line of JSON."""
    os.nice(10)
    url, kind, box = sys.argv[1:]
    for row in read_file(url, kind, tuple(json.loads(box))):
        print(json.dumps(row))


if __name__ == "__main__":
    main()
