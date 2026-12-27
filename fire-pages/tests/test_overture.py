"""The saved list of addresses and businesses near home."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from fire_pages import overture
from fire_pages.overture import Addresses, box_around, read_file
from fire_pages.store import Call

from .conftest import DETAILS, HOME, Rig
from .test_app import needs_ffmpeg, run_call

AREA = "Springfield, IL"
RELEASE = "release/2026-01-21.0"


def spot(lat: float, lon: float) -> dict[str, float]:
    return {"xmin": lon, "xmax": lon, "ymin": lat, "ymax": lat}


def address(
    number: str, street: str, lat: float, lon: float, town: str = "SPRINGFIELD"
) -> dict[str, Any]:
    return {
        "number": number,
        "street": street,
        "postal_city": town,
        "address_levels": [{"value": "IL"}, {"value": "EXAMPLE TOWNSHIP"}],
        "bbox": spot(lat, lon),
    }


def place(name: str, street: str, confidence: float = 0.9) -> dict[str, Any]:
    return {
        "names": {"primary": name},
        "addresses": [{"freeform": street, "locality": "Springfield"}],
        "confidence": confidence,
        # Pinned far from its address, as some are.
        "bbox": spot(40.1, -89.1),
    }


ADDRESSES = [
    address("5", "OAK Avenue", 40.01, -89.01),
    address("5", "OAK Avenue", 40.0102, -89.0102),  # another unit
    address("7", "North ELM Street", 40.02, -89.0),
    address("7", "South ELM Street", 40.0201, -89.0),
    address("8", "PINE Street", 40.02, -89.0),
    address("8", "PINE Street", 40.05, -89.0),
    address("9", "MAPLE Road", 40.03, -89.0, "MT NORTHVILLE"),
    address("5", "FAR Avenue", 45.0, -80.0),
]
PLACES = [
    place("Oak Home", "5 N Oak Ave"),
    place("Nowhere Inn", "99 Oak Ave"),
    place("Doubtful Deli", "5 Oak Ave", 0.1),
]


@pytest.fixture
def files(tmp_path: Path) -> Path:
    for folder, rows in (
        ("theme=addresses/type=address", ADDRESSES),
        ("theme=places/type=place", PLACES),
    ):
        path = tmp_path / "map" / RELEASE / folder / "part 1.parquet"
        path.parent.mkdir(parents=True)
        # Small groups, so that some lie wholly outside the area.
        pq.write_table(pa.Table.from_pylist(rows), path, row_group_size=1)
    (tmp_path / "map/release/2025-12-17.0").mkdir()
    return tmp_path / "map"


@pytest.fixture
def listed(tmp_path: Path) -> Addresses:
    """The same list without the download."""
    found = Addresses(tmp_path / "listed.db")
    rows = [
        [
            f"{a['number']} {a['street']}",
            [a["postal_city"], "EXAMPLE TOWNSHIP"],
            a["bbox"]["ymin"],
            a["bbox"]["xmin"],
        ]
        for a in ADDRESSES
    ]
    found._save(box_around(HOME), rows, [["Oak Home", "5 N Oak Ave", "Springfield"]])
    return found


@pytest.mark.parametrize(
    ("said", "point"),
    [
        ("5 Oak Avenue", (40.0101, -89.0101)),  # the middle of its units
        ("5 N Oak Ave", (40.0101, -89.0101)),  # the list has no side
        ("5 Oak Ave, Room 3", (40.0101, -89.0101)),
        ("5 Oak Ave, Springfield, IL", (40.0101, -89.0101)),
        ("5 Oak Ave, Example Township", (40.0101, -89.0101)),
        ("5 Oak Ave, Shelbyville, IL", None),
        ("5 Oak Street", None),  # another type of road
        ("6 Oak Avenue", None),  # the number is never stretched
        ("7 North Elm Street", (40.02, -89.0)),
        ("7 Elm Street", None),  # two places
        ("8 Pine Street", None),  # listed miles apart
        ("9 Maple Rd, Mount Northville, IL", (40.03, -89.0)),
        ("9 Maple Rd", None),  # another town
        ("Oak Avenue", None),
        ("", None),
    ],
)
def test_find(listed: Addresses, said: str, point: tuple[float, float] | None) -> None:
    assert listed.find(said, AREA) == point


def test_no_list_yet(tmp_path: Path) -> None:
    empty = Addresses(tmp_path / "none.db")
    assert empty.find("5 Oak Avenue", AREA) is None
    assert empty.businesses() == []
    (tmp_path / "none.db").write_text("damaged" * 1000)
    assert empty.find("5 Oak Avenue", AREA) is None


async def test_download(rig: Rig, files: Path) -> None:
    rig.fake.overture = files
    call = Call("old", "2025-01-02T15:00:00", "test", status="done")
    call.address, call.address_sure = "5 Oak Ave", True
    rig.pipeline.store.save(call)
    await rig.pipeline.refresh_roads()
    # A call the lookup had missed is placed once the list is there.
    placed = rig.pipeline.store.get("old")
    assert placed is not None
    assert (placed.latitude, placed.longitude) == (40.0101, -89.0101)
    assert rig.fake.lookups == []
    assert [(p["name"], p["lat"]) for p in rig.pipeline.addresses.businesses()] == [
        ("Oak Home", 40.0101),  # where its address is, not its own pin
        ("Nowhere Inn", None),
    ]
    # Kept for a month.
    reads = len(rig.fake.overture_reads)
    await rig.pipeline.refresh_roads()
    assert len(rig.fake.overture_reads) == reads


async def test_failed_download_waits_a_day(rig: Rig, files: Path) -> None:
    addresses = rig.pipeline.addresses
    assert not await addresses.refresh(HOME)
    rig.fake.overture = files
    assert not await addresses.refresh(HOME)
    addresses._tried -= overture.RETRY_AFTER
    assert await addresses.refresh(HOME)


async def test_waits_for_memory(
    rig: Rig, files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig.fake.overture = files
    monkeypatch.setattr(overture, "_free_kb", lambda: overture.MIN_FREE_KB - 1)
    assert not await rig.pipeline.addresses.refresh(HOME)
    monkeypatch.undo()
    assert await rig.pipeline.addresses.refresh(HOME)


def test_rows_outside_are_left_out(
    files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = files / RELEASE / "theme=addresses/type=address/part 1.parquet"
    monkeypatch.setattr(overture, "_Remote", lambda _: path)
    rows = json.dumps(list(read_file("", "address", box_around(HOME))))
    assert "PINE" in rows
    assert "FAR" not in rows


@needs_ffmpeg
async def test_the_list_comes_before_the_lookup(rig: Rig, files: Path) -> None:
    rig.fake.overture = files
    await rig.pipeline.refresh_roads()
    found = DETAILS | {"kind": "medical", "address": "5 Oak Avenue"}
    call = await run_call(rig, **found, business="Oak Home", address_sure=True)
    assert (call["latitude"], rig.fake.lookups) == (40.0101, [])
    # "5 N Oak Ave" on the map and "5 Oak Avenue" on the radio agree.
    assert call["address_sure"]
