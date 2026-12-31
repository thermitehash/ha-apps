"""Known places: business names, addresses and what they fill in."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from fire_pages.book import Book, Place, address_key
from fire_pages.store import Call

from .conftest import DETAILS, STAMP, Rig
from .test_app import needs_ffmpeg, run_call

AREA = "Mt. Example, IL"
PATH = f"/api/calls/{STAMP}/correct"
CARE = "Example Care Home"


def known(key: str = "old", **fields: Any) -> Call:
    whole: dict[str, Any] = {
        "status": "done",
        "business": CARE,
        "address": "12 Example Avenue",
        "address_sure": True,
        "nature": "Fall",
    }
    return Call(key, "2025-01-02T15:00:00", "test", **(whole | fields))


@pytest.mark.parametrize(
    ("other", "same"),
    [
        ("12 example ave", True),
        ("12 Example Ave. Room 29", True),
        ("12 Example Avenue, Mount Example, IL", True),
        ("12 Example Avenue, Springfield, IL", False),
        ("13 Example Avenue", False),
        ("12 N Example Avenue", False),
        ("12 Example Street", False),
    ],
)
def test_same_address(other: str, same: bool) -> None:
    found = address_key(other, AREA) == address_key("12 Example Avenue", AREA)
    assert found is same


def test_names() -> None:
    listed = [Place("9 Test Road", "The Test Lodge of Example", (40.0, -89.0))]
    calls = [known("a"), known("b"), known("c", address="1 Oak Lane", business="")]
    calls.append(
        known("d", address="5 Doubt Road", business="Doubt", address_sure=False)
    )
    book = Book(calls, listed, AREA)
    assert [(p.name, p.calls) for p in book.places] == [
        (CARE, 2),
        ("", 1),
        ("The Test Lodge of Example", 0),
    ]
    assert book.address_of("example care home") == "12 Example Avenue"
    assert book.address_of("Test Lodge") == "9 Test Road"
    assert (
        book.address_of("Test") == book.address_of("") == book.address_of("Doubt") == ""
    )
    assert book.business_at("9 Test Rd") == "The Test Lodge of Example"
    # One name at two addresses settles nothing.
    calls.append(known("e", address="77 Far Road"))
    assert Book(calls, listed, AREA).address_of(CARE) == ""


@pytest.mark.parametrize(
    ("typed", "heard", "on_map", "name"),
    [
        ([], [CARE], [], CARE),
        ([], [], ["The Lodge"], "The Lodge"),
        ([], ["Lodge Senior Living"], ["The Lodge"], "Lodge Senior Living"),
        (["Oak Home"], [CARE], ["The Lodge"], "Oak Home"),
        ([], [CARE], ["The Lodge"], ""),
        ([], [CARE, "Oak Home"], [], ""),
        # Two businesses share the building, so a page there can be for either.
        (["Oak Home"], [], ["Oak Home", "Test Deli"], ""),
    ],
)
def test_business_at(
    typed: list[str], heard: list[str], on_map: list[str], name: str
) -> None:
    calls = [known(n, business=n, corrected={"business": ""}) for n in typed]
    calls += [known(n, business=n) for n in heard]
    calls.append(known("app", business="Old Name", business_known=True))
    listed = [Place("12 Example Avenue", n) for n in on_map]
    assert Book(calls, listed, AREA).business_at("12 Example Ave, Room 3") == name


async def test_one_name_for_every_call_there(rig: Rig) -> None:
    """Known from one call, shown on all; what was typed or cleared stays."""
    store = rig.pipeline.store

    def names() -> dict[str, str]:
        return {call.key: call.business for call in store.all()}

    store.save(known("heard"))
    store.save(known(STAMP, business="", room="29"))
    store.save(known("cleared", business="", corrected={"business": CARE}))
    store.save(known("other", business="", address="13 Example Avenue"))
    await rig.pipeline.refresh_roads()
    assert names() == {"heard": CARE, STAMP: CARE, "cleared": "", "other": ""}

    # Saving the page as it is doesn't make the name the user's own.
    _, call = await rig.post(PATH, json={"business": CARE, "details": "Fell"})
    assert "business" not in call["corrected"]
    # A name typed on one call replaces those that the app filled in.
    first = store.get("heard")
    assert first is not None
    await rig.pipeline.correct(first, {"business": "Example Lodge"})
    assert names()[STAMP] == "Example Lodge"
    # Another address, another name.
    await rig.post(PATH, json={"address": "13 Example Avenue"})
    assert names()[STAMP] == ""
    await rig.post(PATH, json={"address": "12 Example Avenue"})
    assert names()[STAMP] == "Example Lodge"
    await rig.post(PATH, json={"business": ""})
    await rig.pipeline.refresh_roads()
    assert (names()[STAMP], names()["cleared"]) == ("", "")
    assert rig.fake.pushes == []


@needs_ffmpeg
@pytest.mark.parametrize(
    ("heard", "address", "sure"),
    [
        ("", "12 Example Avenue", False),
        ("12 Example Ave", "12 Example Ave", True),
        ("13 Example Ave", "13 Example Ave", False),
    ],
)
async def test_a_known_business(rig: Rig, heard: str, address: str, sure: bool) -> None:
    rig.pipeline.store.save(known())
    rig.fake.transcript = "Mumble"
    call = await run_call(
        rig, business=CARE, address=heard, address_sure=heard.startswith("13")
    )
    assert (call["address"], call["address_sure"]) == (address, sure)


@needs_ffmpeg
async def test_a_place_set_once_is_kept(rig: Rig) -> None:
    rig.fake.points = []
    waiting = known("old", business="", address="12 Example Ave")
    rig.pipeline.store.save(waiting)
    await run_call(rig, business=CARE, address="12 Example Avenue", address_sure=True)
    await rig.post(PATH, json={"point": [40.1, -89.0]})
    # The other call there is placed too, and so is the next one.
    old = rig.pipeline.store.get("old")
    assert old is not None
    assert (old.latitude, old.corrected) == (40.1, {})
    later = STAMP.replace("153045", "183045")
    await rig.post("/api/submit", json={"text": f"PAGE AUDIO! {later}"})
    call = await rig.settle()
    assert (call["key"], call["latitude"]) == (later, 40.1)
    places = await (await rig.client.get("/api/places")).json()
    assert places == [{"name": CARE, "address": "12 Example Avenue", "calls": 3}]


async def test_two_corrections_at_once_both_stay(rig: Rig) -> None:
    rig.pipeline.store.save(known(STAMP))
    await asyncio.gather(
        rig.post(PATH, json={"address": "7 Test Road"}),
        rig.post(PATH, json={"severity": "Delta"}),
        rig.post(PATH, json={"units": "Medic 1"}),
    )
    call = rig.pipeline.store.get(STAMP)
    assert call is not None
    assert (call.address, call.severity, call.units) == (
        "7 Test Road",
        "Delta",
        "Medic 1",
    )


async def test_places_from_the_map(rig: Rig) -> None:
    tags = {"addr:housenumber": "12", "addr:street": "Example Avenue"}
    near = {"lat": 40.01, "lon": -89.0}
    rig.fake.businesses = [
        {"tags": tags | {"name": CARE, "addr:city": "Springfield"}, "center": near},
        {"tags": tags | {"name": "Far Inn", "addr:city": "Shelbyville"}, **near},
    ]
    rig.pipeline.store.save(known(business=""))
    await rig.pipeline.refresh_roads()
    found = [(p.name, p.address) for p in rig.pipeline.book().places]
    assert found == [
        (CARE, "12 Example Avenue"),
        ("Far Inn", "12 Example Avenue, Shelbyville, IL"),
    ]
    call = rig.pipeline.store.get("old")
    assert call is not None
    assert call.latitude == 40.01


@needs_ffmpeg
@pytest.mark.parametrize(
    ("kind", "card", "nature", "asked"),
    [
        ("medical", "Falls", "Falls", ["severity"]),
        ("medical", "unclear", "", ["nature", "severity"]),
        ("medical", "Broken Toe", "", ["nature", "severity"]),
        ("lift_assist", "Falls", "Help getting up", []),
    ],
)
async def test_medical_nature_is_a_card(
    rig: Rig, kind: str, card: str, nature: str, asked: list[str]
) -> None:
    details = DETAILS | {"kind": kind, "card": card, "nature": "Help getting up"}
    call = await run_call(rig, **details, address_sure=True)
    assert (call["nature"], call["needs"]) == (nature, asked)


async def test_a_blank_call_is_filled_in(rig: Rig) -> None:
    blank = known(STAMP, nature="", business="", transcript="Engine 1, alarm")
    blank.corrected = {"address": "1 Example Avenue"}
    rig.pipeline.store.save(blank)
    rig.pipeline.catch_up()
    call = await rig.settle()
    assert (call["nature"], call["units"]) == ("Smoke alarm", "Engine 1, Tanker 2")
    # Nothing set by hand changes, and an old call never alerts.
    assert call["address"] == "12 Example Avenue"
    assert rig.fake.pushes == []
