"""Addresses in their proper form. All of them are made up."""

from __future__ import annotations

from dataclasses import asdict

import pytest

from fire_pages.overture import Addresses, box_around
from fire_pages.store import Call
from fire_pages.tidy import Road, spellings, tidied

from .conftest import Rig

HOME = (40.0, -89.0)
AREA = "Springfield, IL"
KNOWN = spellings(["South McExample Drive", "O'Oak Lane", "North Oak Avenue"])


@pytest.mark.parametrize(
    ("said", "listed", "proper"),
    [
        ("12 smythe point ct", ("smythe pointe", "", "ct"), "12 Smythe Pointe Ct"),
        ("12 Example Street", ("example", "", "st"), "12 Example St"),
        ("12 South Example Dr.", None, "12 S Example Dr"),
        ("12 n. example road", None, "12 N Example Rd"),
        ("12 EXAMPLE ST, SPRINGFIELD, IL", None, "12 Example St, Springfield, IL"),
        ("12 example st, oak park, il", None, "12 Example St, Oak Park, IL"),
        ("12 example dr", ("example", "s", "dr"), "12 S Example Dr"),
        # The map knows the capitals; without it, what was typed stays.
        ("12 s mcexample dr", None, "12 S McExample Dr"),
        ("12 ooak ln", None, "12 O'Oak Ln"),
        ("12 MacSmith St", None, "12 MacSmith St"),
        # A list that leaves the side or type out takes nothing away.
        ("12 n elm rd", ("elm", "", ""), "12 N Elm Rd"),
        ("3400 us route 9", None, "3400 US Route 9"),
        ("Route 9 and E Oak St", None, "Route 9 and E Oak St"),
        ("route 9 and e oak st", None, "Route 9 and E Oak St"),
        # Nothing may be lost.
        ("12 oak st apt 4", None, "12 oak st apt 4"),
        ("the old mill", None, "the old mill"),
    ],
)
def test_tidied(said: str, listed: Road | None, proper: str) -> None:
    """The proper form, which stays the same when it is done again."""
    assert tidied(said, listed, KNOWN) == proper
    assert tidied(proper, listed, KNOWN) == proper


def listing(addresses: Addresses) -> None:
    """Save a list of made-up addresses."""
    addresses._save(
        box_around(HOME),
        [
            ["12 Smythe Pointe Court", ["Springfield"], 40.01, -89.0],
            ["14 North Oak Avenue", ["Springfield"], 40.02, -89.0],
            ["14 South Oak Avenue", ["Springfield"], 40.02, -89.001],
        ],
        [],
    )


def test_listed(rig: Rig) -> None:
    """Only the one listed address at that very spot counts."""
    addresses = rig.pipeline.addresses
    listing(addresses)
    here = (40.011, -89.0)
    assert addresses.listed("12 smyth point ct", AREA, here) == (
        "smythe pointe",
        "",
        "ct",
    )
    assert addresses.listed("12 smyth point ct", AREA, (40.1, -89.0)) is None
    assert addresses.listed("12 smyth point rd", AREA, here) is None
    assert addresses.listed("13 smyth point ct", AREA, here) is None
    assert addresses.listed("14 oak ave", AREA, (40.02, -89.0)) is None
    assert addresses.listed("14 n oak ave", AREA, (40.02, -89.0)) == ("oak", "n", "ave")


async def test_saved_calls(rig: Rig) -> None:
    """Saved calls get it too, and nothing else about them changes."""
    listing(rig.pipeline.addresses)
    store = rig.pipeline.store
    for key, address, lat in (
        ("found", "12 smythe point ct", 40.01),
        ("lost", "99 nowhere lane", None),
    ):
        store.save(
            Call(
                key,
                "2026-01-02T15:30:45",
                "test",
                status="done",
                address=address,
                address_sure=True,
                latitude=lat,
                longitude=lat and -89.0,
                corrected={"address": "12 smite point"},
                transcript="12 smite point, as it was said.",
            )
        )
    before = {call.key: asdict(call) for call in store.all()}
    await rig.pipeline.refresh_roads()
    after = {call.key: asdict(call) for call in store.all()}
    assert after["lost"] == before["lost"]
    assert after["found"]["address"] == "12 Smythe Pointe Ct"
    changed = {k for k, v in after["found"].items() if v != before["found"][k]}
    assert changed <= {"address", "maps_url", "miles", "risk", "risk_reason"}
    assert not rig.fake.pushes
