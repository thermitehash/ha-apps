"""Page numbers and repeat pages."""

from __future__ import annotations

from typing import Any

import pytest

from fire_pages.pages import find_repeat, missing_pages
from fire_pages.store import Call

from .conftest import FOLDER, STAMP, Rig
from .test_app import needs_ffmpeg

LATER = "01022026154500"


def page(key: str, at: str, number: int = 0, **fields: Any) -> Call:
    values = {"kind": "medical", "address": "12 North Example Street"} | fields
    return Call(key, at, "test", status="done", page_number=number, **values)


def alert(stamp: str, number: int) -> dict[str, str]:
    return {
        "text": f"PAGE AUDIO! {stamp} http://ftrpage.com/{FOLDER}/"
        f"FTR000%20PAGE%20AUDIO%20{stamp}.mp3 #{number}"
    }


def test_missing_pages() -> None:
    calls = [
        page("a", "2026-01-02T08:00:00", 2),
        page("b", "2026-01-02T09:00:00", 5),
        page("c", "2026-01-02T09:30:00"),
        page("d", "2026-01-03T00:10:00", 1),  # the count starts again
        page("e", "2026-01-04T00:10:00"),
    ]
    assert missing_pages(calls) == {
        "2026-01-02": {"latest": 5, "missing": [1, 3, 4], "unnumbered": 1}
    }
    assert missing_pages([]) == {}


@pytest.mark.parametrize(
    ("fields", "at", "repeat"),
    [
        ({}, "2026-01-02T15:59:00", True),
        ({"address": "12 N. Example St, Springfield"}, "2026-01-02T15:59:00", True),
        ({"address": "12 Example"}, "2026-01-02T15:01:00", True),
        ({}, "2026-01-02T16:31:00", False),
        ({"address": "12 South Example Street"}, "2026-01-02T15:59:00", False),
        ({"address": "12 Example Court"}, "2026-01-02T15:59:00", False),
        ({"address": "14 North Example Street"}, "2026-01-02T15:59:00", False),
        ({"address": ""}, "2026-01-02T15:59:00", False),
        ({"kind": "crash"}, "2026-01-02T15:59:00", False),
        ({"kind": "unknown"}, "2026-01-02T15:59:00", False),
    ],
)
def test_find_repeat(fields: dict[str, Any], at: str, repeat: bool) -> None:
    first = page("first", "2026-01-02T15:30:00", address="12 N Example Street")
    assert find_repeat(page("new", at, **fields), [first]) == (
        "first" if repeat else ""
    )


@pytest.mark.parametrize(
    ("one", "other", "repeat"),
    [
        ("Room 12", "room 14, second floor", False),
        ("Apt 3B", "apartment 3b", True),
        ("Room 12", "chest pain", True),
        ("Unit 12 respond", "Unit 14 respond", True),  # a fire unit, not a home
    ],
)
def test_other_room_is_another_call(one: str, other: str, repeat: bool) -> None:
    first = page("first", "2026-01-02T15:30:00", transcript=one)
    second = page("new", "2026-01-02T15:40:00", details=other)
    assert find_repeat(second, [first]) == ("first" if repeat else "")


@needs_ffmpeg
async def test_repeat_page_and_gap(rig: Rig) -> None:
    await rig.post("/api/submit", json=alert(STAMP, 2))
    first = await rig.settle()
    assert (first["page_number"], first["repeat_of"]) == (2, "")
    assert "Page 2 today. Not in the app: 1." in rig.fake.pushes[0][1]["message"]
    await rig.post("/api/submit", json=alert(LATER, 4))
    second = await rig.settle()
    assert (second["key"], second["repeat_of"]) == (LATER, STAMP)
    # A repeat is never silent.
    push = rig.fake.pushes[1][1]
    assert push["title"] == "3:45 PM Repeat page: Smoke alarm"
    assert "Not in the app: 1, 3." in push["message"]
    body = await (await rig.client.get("/api/calls")).json()
    assert body["gaps"]["2026-01-02"]["missing"] == [1, 3]
    # An older page fills its gap and doesn't mention the newer ones.
    await rig.post("/api/submit", json=alert("01022026120000", 1))
    await rig.settle()
    assert "Not in the app" not in rig.fake.pushes[2][1]["message"]


@needs_ffmpeg
async def test_repeats_can_be_changed_by_hand(rig: Rig) -> None:
    await rig.post("/api/submit", json=alert(STAMP, 1))
    await rig.settle()
    await rig.post("/api/submit", json=alert(LATER, 2))
    await rig.settle()
    first, second = (f"/api/calls/{key}/correct" for key in (STAMP, LATER))
    # A main call can't become a repeat, and nothing repeats itself.
    for path, body in (
        (first, {"repeat_of": LATER}),
        (second, {"repeat_of": LATER}),
        (second, {"repeat_of": "nope"}),
        (second, {"repeat_of": 3}),
        (second, {"page_number": "x"}),
        (second, {"page_number": "1000"}),
    ):
        assert (await rig.post(path, json=body))[0] == 400
    _, call = await rig.post(second, json={"repeat_of": "", "page_number": "3"})
    assert (call["repeat_of"], call["page_number"]) == ("", 3)
    # Set by hand, it stays that way.
    _, call = await rig.post(second, json={"nature": "Something else"})
    assert call["repeat_of"] == ""
    _, call = await rig.post(second, json={"repeat_of": STAMP, "page_number": ""})
    assert (call["repeat_of"], call["page_number"]) == (STAMP, 0)


async def test_number_is_added_to_a_saved_page(rig: Rig) -> None:
    rig.pipeline.store.save(page(STAMP, "2026-01-02T15:30:45"))
    await rig.post("/api/submit", json=alert(STAMP, 7))
    assert (await rig.settle())["page_number"] == 7
    assert rig.fake.downloads == []


async def test_deleting_the_main_call_keeps_its_repeats(rig: Rig) -> None:
    store = rig.pipeline.store
    store.save(page("a", "2026-01-02T15:00:00"))
    store.save(page("b", "2026-01-02T15:10:00", repeat_of="a"))
    store.save(page("c", "2026-01-02T15:20:00", repeat_of="a"))
    status, _ = await rig.post("/api/calls/a/delete")
    assert status == 200
    assert {c.key: c.repeat_of for c in store.all()} == {"b": "", "c": "b"}
