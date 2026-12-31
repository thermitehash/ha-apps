"""An address that was corrected gets its place on the map."""

from typing import Any

import pytest

from fire_pages.overture import Addresses, box_around
from fire_pages.pipeline import full_address
from fire_pages.store import Call

from .conftest import STAMP, Rig

HOME = (40.0, -89.0)
AREA = "Springfield, IL"
# Test Road runs on past the town line, where the post office is another town's.
LISTED = [
    ["400 Test Rd", ["Springfield"], 40.02, -89.0],
    ["420 Test Rd", ["Springfield"], 40.021, -89.0],
    ["380 Test Rd", ["Shelbyville"], 40.017, -89.0],
    ["7 N Example St", ["Springfield"], 40.03, -89.0],
    ["7 S Example St", ["Springfield"], 40.031, -89.0],
    ["9 Smyth Rd", ["Springfield"], 40.05, -89.0],
    ["5 Far St", ["Springfield"], 40.0, -89.1],
    ["6 Far St", ["Shelbyville"], 40.1, -89.0],
]


@pytest.fixture
def listed(rig: Rig) -> Addresses:
    addresses = rig.pipeline.addresses
    addresses._save(box_around(HOME), LISTED, [])
    rig.fake.points = []
    return addresses


def saved(rig: Rig, **values: Any) -> Call:
    fields: dict[str, Any] = {
        "status": "done",
        "kind": "medical",
        "nature": "Falls",
        "severity": "Alpha",
        "address": "380 South Test Road",
        "address_sure": True,
    }
    call = Call(STAMP, "2026-01-02T15:30:45", "test", **fields | values)
    rig.pipeline.store.save(call)
    return call


async def correct(rig: Rig, **changes: Any) -> dict[str, Any]:
    status, call = await rig.post(f"/api/calls/{STAMP}/correct", json=changes)
    assert status == 200
    assert isinstance(call, dict)
    return call


async def look_up(rig: Rig, address: str) -> dict[str, Any]:
    status, answer = await rig.post(
        f"/api/calls/{STAMP}/look_up", json={"address": address}
    )
    assert status == 200
    assert isinstance(answer, dict)
    return answer


def test_over_the_line(listed: Addresses) -> None:
    """Only a road that runs on from town is followed into the next one."""
    there = ((40.017, -89.0), "shelbyville")
    assert listed.over_the_line("380 Test Road", AREA) == there
    assert listed.over_the_line("380 Test Road, Springfield, IL", AREA) == there
    for other in (
        "380 Test Street",  # another type of road
        "380 Test Road, Northville, IL",  # another town was said
        "400 Test Road",  # listed in town
        "6 Far Street",  # the same name, miles away
        "381 Test Road",
        "",
    ):
        assert listed.over_the_line(other, AREA) is None


def test_near(listed: Addresses) -> None:
    """The same number comes first, then the houses closest by number."""
    assert [text for text, *_ in listed.near("7 Example St", AREA)] == [
        "7 N Example St",
        "7 S Example St",
    ]
    assert [text for text, *_ in listed.near("390 Test Rd", AREA)] == [
        "400 Test Rd",
        "420 Test Rd",
        "380 Test Rd, Shelbyville, IL",
    ]
    assert listed.near("9 Smith Rd", AREA) == [("9 Smyth Rd", (40.05, -89.0), True)]
    assert listed.near("Test Rd", AREA) == listed.near("9 Nowhere Rd", AREA) == []


@pytest.mark.parametrize(
    ("address", "full"),
    [
        ("5 Test Rd", "5 Test Rd, Springfield, IL"),
        ("5 Test Rd, Springfield", "5 Test Rd, Springfield"),
        ("5 Test Rd, Shelbyville, IL", "5 Test Rd, Shelbyville, IL"),
    ],
)
def test_full_address(address: str, full: str) -> None:
    assert full_address(address, AREA) == full


@pytest.mark.usefixtures("listed")
async def test_correcting_maps_at_once(rig: Rig) -> None:
    """Place, distance and link follow the new address, without an alert."""
    saved(rig, checked=["place"])
    call = await correct(rig, address="380 Test Road")
    assert (call["latitude"], call["longitude"]) == (40.017, -89.0)
    assert call["miles"] is not None
    assert call["address"] == "380 Test Road"
    assert "Shelbyville" in call["maps_url"]
    assert call["needs"] == []
    assert not rig.fake.pushes

    # A new address that isn't found is asked about again, though it was once.
    call = await correct(rig, address="390 Test Road")
    assert call["latitude"] is None
    assert call["needs"] == ["place"]
    call = await correct(rig, address="391 Test Road", checked=["place"])
    assert call["needs"] == []


@pytest.mark.usefixtures("listed")
async def test_corrected_before(rig: Rig) -> None:
    """A call corrected with an older version is placed, its wording kept."""
    saved(
        rig,
        address="380 Test Road",
        checked=["address_sure", "place"],
        corrected={"address": "380 South Test Road"},
        reviewed=True,
    )
    await rig.pipeline.refresh_roads()
    call = rig.pipeline.store.get(STAMP)
    assert call is not None
    assert (call.latitude, call.address) == (40.017, "380 Test Road")
    assert not rig.fake.pushes


async def test_spot_set_by_hand(rig: Rig) -> None:
    """It stays for the same address, and goes with another one."""
    saved(rig, address="1 Test Road")
    await correct(rig, point=[40.2, -89.2])
    assert (await correct(rig, address="1 Test Rd"))["latitude"] == 40.2
    assert (await look_up(rig, "1 Test Road"))["found"]["point"] == [40.2, -89.2]
    call = await correct(rig, address="123 Example Street")
    assert call["latitude"] == 40.1
    assert "point" not in call["corrected"]


@pytest.mark.usefixtures("listed")
async def test_look_up(rig: Rig) -> None:
    """The page hears where an address is, or what is close. Nothing is saved."""
    saved(rig)
    found = await look_up(rig, "400 Test Rd")
    assert found["found"]["point"] == [40.02, -89.0]
    assert found["closest"] == []
    assert not rig.fake.lookups
    several = await look_up(rig, "7 Example St")
    assert several["found"] is None
    assert [(c["address"], c["same"]) for c in several["closest"]] == [
        ("7 N Example St", True),
        ("7 S Example St", True),
    ]
    call = rig.pipeline.store.get(STAMP)
    assert call is not None
    assert call.address == "380 South Test Road"

    # The Census may know two; both are offered.
    rig.fake.points = [(40.01, -89.0), (40.02, -89.0)]
    rig.fake.matched = "12 N OTHER ST, SPRINGFIELD, IL, 62701"
    census = await look_up(rig, "12 Other St")
    assert [c["address"] for c in census["closest"]] == [
        "12 N Other St, Springfield, IL"
    ] * 2
    rig.pipeline.places._url = "http://127.0.0.1:1"
    assert (await look_up(rig, "12 Other St"))["failed"]
    status, _ = await rig.post(f"/api/calls/{STAMP}/look_up", json={"address": 5})
    assert status == 400
    missing = await rig.client.post(
        "/api/calls/none/look_up", json={}, headers={"X-CSRF": rig.page.token}
    )
    assert missing.status == 404


@pytest.mark.usefixtures("listed")
async def test_fix_in_the_transcript(rig: Rig) -> None:
    """A tapped word fixes the address too, but only the call's own."""
    call = saved(
        rig,
        address="400 Tess Rd",
        transcript="Falls at 400 Tess Rd. Come in from 9 Smyth Rd. Again, 400 Tess Rd.",
    )

    async def fix(at: int, was: str, text: str) -> dict[str, Any]:
        body = {"start": at, "end": at + 1, "was": was, "text": text}
        status, answer = await rig.post(f"/api/calls/{STAMP}/words", json=body)
        assert status == 200
        assert isinstance(answer, dict)
        return answer

    assert (await fix(8, "9", "11"))["address"] == "400 Tess Rd"
    assert (await fix(3, "Tess", "Test"))["address"] == "400 Test Rd"
    now = rig.pipeline.store.get(call.key)
    assert now is not None
    assert now.latitude == 40.02
    assert now.corrected["address"] == "400 Tess Rd"
    assert (await fix(13, "Tess", "Test"))["address"] == "400 Test Rd"

    # The text box does the same, though the form still has the old address.
    now = rig.pipeline.store.get(call.key)
    assert now is not None
    text = now.transcript.replace("400", "420")
    fixed = await correct(rig, transcript=text, address="400 Test Rd")
    assert (fixed["address"], fixed["latitude"]) == ("420 Test Rd", 40.021)
    assert not rig.fake.pushes
