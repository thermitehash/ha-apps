"""Rooms, earlier calls to an address and possible repeat patients."""

from __future__ import annotations

from typing import Any

import pytest

from fire_pages.calls import (
    room_key,
    room_label,
    rooms_from_words,
    sex_from_words,
    tidy_room,
)
from fire_pages.current import current_call
from fire_pages.history import History
from fire_pages.store import Call

from .conftest import DETAILS, STAMP, Rig
from .test_app import needs_ffmpeg, run_call

AREA = "Springfield, IL"
PATH = f"/api/calls/{STAMP}/correct"


@pytest.mark.parametrize(
    ("said", "rooms"),
    [
        ("at Example Care Home, room 29, room 29", {"29"}),
        ("Room number 112 for an 83 year old", {"112"}),
        ("room twenty-nine", {"29"}),
        ("room 29 a 83 year old", {"29"}),
        ("apartment 4B", {"Apt 4B"}),
        ("room 29. Again, room 27", {"29", "27"}),
        ("in the living room, 2 patients", set()),
        ("engine unit 5", set()),
    ],
)
def test_rooms_from_words(said: str, rooms: set[str]) -> None:
    assert rooms_from_words(said) == rooms


def test_room_names() -> None:
    assert [tidy_room(t) for t in ("room 29", " 29 ", "apt. 4", "B wing")] == [
        "29",
        "29",
        "Apt 4",
        "B wing",
    ]
    assert room_key("29") == room_key("Room 29") != room_key("Apt 4")
    assert (room_label("29"), room_label("Apt 4"), room_label("")) == (
        "Room 29",
        "Apt 4",
        "",
    )
    assert sex_from_words("an 83 year old female") == "female"
    assert sex_from_words("a woman with a man") == ""


def visit(key: str, day: str, **fields: Any) -> Call:
    whole: dict[str, Any] = {
        "status": "done",
        "kind": "medical",
        "nature": "Falls",
        "address": "12 Example Street",
        "address_sure": True,
        "room": "29",
        "age": "83",
        "transcript": "an 83 year old female",
    }
    return Call(key, f"{day}T15:00:00", "test", **(whole | fields))


NOW = visit("now", "2026-01-20", nature="Breathing Problems")


@pytest.mark.parametrize(
    ("fields", "listed", "flagged"),
    [
        ({}, True, True),
        ({"address": "12 Example St.", "room": "Room 29"}, True, True),
        ({"age": "", "transcript": ""}, True, True),
        ({"age": "82"}, True, True),
        # Someone else in that room.
        ({"age": "97"}, True, False),
        ({"transcript": "an 83 year old male"}, True, False),
        ({"room": "27"}, True, False),
        ({"room": ""}, True, False),
        ({"kind": "fire_alarm"}, True, False),
        ({"address": "14 Example Street"}, False, False),
        ({"address": "12 Example Street, Othertown, IL"}, False, False),
        ({"repeat_of": "other"}, False, False),
        ({"status": "failed"}, False, False),
    ],
)
def test_earlier_calls(fields: dict[str, Any], listed: bool, flagged: bool) -> None:
    old = visit("old", "2025-12-03", **fields)
    history = History([NOW, old], AREA)
    assert history.earlier(NOW) == ([old] if listed else [])
    assert history.same_patient(NOW) == ([old] if flagged else [])
    assert history.earlier(old) == []


def test_when_earlier_calls_count() -> None:
    years = [visit(day, day) for day in ("2024-12-01", "2025-06-01", "2026-01-19")]
    later = visit("later", "2026-02-01")
    history = History([later, NOW, *years], AREA)
    assert [c.key for c in history.earlier(NOW)] == ["2026-01-19", "2025-06-01"]
    # Without a room there is nothing to compare.
    assert (
        History([NOW, *years], AREA).same_patient(visit("x", "2026-01-21", room=""))
        == []
    )
    # A repeat page is not a repeat patient.
    page = visit("page", "2026-01-20", repeat_of="now")
    assert History([NOW, page], AREA).same_patient(page) == []


def test_the_card_view() -> None:
    old = visit("old", "2025-12-03", severity="Alpha")
    other = visit("other", "2025-12-01", room="27")
    current = current_call([NOW, old, other])
    assert current is not None
    history = History([NOW, old, other], AREA)
    view = current.view(history, patient=True)
    assert view["room"] == "Room 29"
    # The flagged call isn't listed a second time.
    assert [line["room"] for line in view["earlier"]] == ["Room 27"]
    [flag] = view["same_patient"]
    assert (flag["title"], flag["level"]) == ("83 yo, Falls", "Alpha")
    hidden = current.view(history, patient=False)
    assert hidden["same_patient"] == []
    assert [line["title"] for line in hidden["earlier"]] == ["Medical call"] * 2


@needs_ffmpeg
async def test_a_page_gets_its_room(rig: Rig) -> None:
    rig.pipeline.store.save(
        visit("old", "2025-12-03", address="123 Example Street", room="29")
    )
    rig.fake.transcript = "EMS call, 123 Example Street, room 29, 84 year old female"
    details = DETAILS | {
        "kind": "medical",
        "card": "Falls",
        "address": "123 Example Street, Room 29",
        "address_sure": True,
    }
    call = await run_call(rig, **details)
    assert (call["address"], call["room"]) == ("123 Example Street", "29")
    assert (call["room_label"], call["same_patient"]) == ("Room 29", ["old"])
    message = rig.fake.pushes[0][1]["message"]
    assert "123 Example Street, Room 29" in message
    assert "Possible repeat patient: same room on Dec 3, 83 yo, Falls" in message
    # A corrected room counts from then on, and the old one can be put back.
    _, call = await rig.post(PATH, json={"room": "room 27"})
    assert (call["room"], call["corrected"]["room"]) == ("27", "29")
    assert call["same_patient"] == []


async def test_saved_calls_get_their_room(rig: Rig) -> None:
    store = rig.pipeline.store
    said = "12 Exampel Street room 29"
    store.save(
        visit("a", "2026-01-02", room="", transcript=said, address_heard="Exampel")
    )
    store.save(
        visit("b", "2026-01-03", room="", transcript=said, corrected={"room": "29"})
    )
    store.save(
        visit("c", "2026-01-04", room="", transcript=said, corrected={"transcript": ""})
    )
    store.save(visit("d", "2026-01-05", room="", transcript="room 29, room 27"))
    rig.pipeline.recover()
    rooms = {}
    for key in "abcd":
        call = store.get(key)
        assert call is not None
        rooms[key] = call.room
    assert rooms == {"a": "29", "b": "", "c": "29", "d": ""}
    kept = store.get("a")
    assert kept is not None
    assert kept.address_heard == "Exampel"
