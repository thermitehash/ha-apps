"""What is read from the words of a page: ages, units and crossings."""

from __future__ import annotations

import pytest

from fire_pages.calls import age_from_words, rooms_from_words, without_room
from fire_pages.roads import crossing

from .conftest import Rig
from .test_look_up import correct, saved


@pytest.mark.parametrize(
    ("said", "age"),
    [
        ("for a AN89 year old female", "89"),
        ("for an 89 year old female", "89"),
        ("BAN89 year old", ""),
        ("Unit 3480 year old female", ""),
    ],
)
def test_age(said: str, age: str) -> None:
    assert age_from_words(said) == age


@pytest.mark.parametrize(
    ("said", "rooms"),
    [
        ("12 Oak Ave. Unit 30, EMS call", {"Unit 30"}),
        ("12 Oak Avenue, unit number 4b for a", {"Unit 4B"}),
        ("12 Oak Ave. Unit 3480 year old, 12 Oak Ave. Unit 30", {"Unit 30"}),
        ("12 Oak Ave. Unit 5 responding", set()),
        ("Mount Example Fire Unit 5, 12 Oak Ave", set()),
        ("12 Oak Ave. Room 3", {"3"}),
    ],
)
def test_unit_after_a_street(said: str, rooms: set[str]) -> None:
    assert rooms_from_words(said) == rooms


def test_without_room() -> None:
    assert without_room("12 Oak Ave. Unit 30") == "12 Oak Ave."
    assert without_room("12 Oak Ave Unit 3, Springfield") == "12 Oak Ave, Springfield"
    assert without_room("12 Oak Ave, Room 3") == "12 Oak Ave"


@pytest.mark.parametrize(
    ("address", "roads"),
    [
        ("Route 9 E Oak St", ("Route 9", "E Oak St")),
        ("IL Route 9 and Oak Street, Shelbyville, IL", ("IL Route 9", "Oak Street")),
        ("Oak St & Test Rd", ("Oak St", "Test Rd")),
        ("Test Rd at Highway 9", ("Test Rd", "Highway 9")),
        ("12 Oak St", None),
        ("Old Oak Hill Rd", None),
        ("Route 9", None),
        ("", None),
    ],
)
def test_crossing(address: str, roads: tuple[str, str] | None) -> None:
    assert crossing(address) == roads


async def test_a_crossing_is_looked_up(rig: Rig) -> None:
    rig.fake.points = [(40.05, -89.0)]
    saved(rig, address="1 Example St", kind="crash")
    call = await correct(rig, address="Route 9 E Oak St")
    assert rig.fake.lookups[-1] == "Route 9 and E Oak St, Springfield, IL"
    assert (call["latitude"], call["needs"]) == (40.05, [])
    # The address stays as it was said; the link opens the spot itself.
    assert call["address"] == "Route 9 E Oak St"
    assert "40.05" in call["maps_url"]
    # A town that was said stays.
    await correct(rig, address="Route 9 at Oak St, Shelbyville, IL")
    assert rig.fake.lookups[-1] == "Route 9 and Oak St, Shelbyville, IL"
