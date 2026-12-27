"""Titles of medical calls: the patient's age and the MPDS card."""

from __future__ import annotations

import pytest

from fire_pages.calls import age_from_typing, age_from_words
from fire_pages.store import Call

from .conftest import DETAILS, STAMP, Rig
from .test_app import needs_ffmpeg, run_call

PATH = f"/api/calls/{STAMP}/correct"


@pytest.mark.parametrize(
    ("said", "age"),
    [
        ("for an 83 year old female", "83"),
        ("an 83-year-old, again an 83 year old", "83"),
        ("eighty-three year old male", "83"),
        ("two year old", "2"),
        ("a 6 month old", "6 months"),
        ("a 1 month old", "1 month"),
        ("for a year old male", ""),
        ("a 30 year old and a 4 year old", ""),
        ("a 971 year old", ""),
        ("room 83", ""),
    ],
)
def test_age_from_words(said: str, age: str) -> None:
    assert age_from_words(said) == age


@pytest.mark.parametrize(
    ("typed", "age"),
    [
        ("", ""),
        ("83", "83"),
        ("83 years old", "83"),
        ("6 months", "6 months"),
        ("83-year-old", "83"),
        ("83 yo", "83"),
        ("old", None),
        ("500", None),
    ],
)
def test_age_from_typing(typed: str, age: str | None) -> None:
    assert age_from_typing(typed) == age


@pytest.mark.parametrize(
    ("kind", "nature", "age", "title"),
    [
        ("medical", "Falls", "83", "83 yo, Falls"),
        ("medical", "Falls", "6 months", "6-month-old, Falls"),
        ("medical", "Falls", "", "Falls"),
        ("medical", "", "83", "83 yo, Medical call"),
        ("medical", "", "", "Medical call"),
        ("medical", "Weak, 83 year old", "83", "83 yo, Medical call"),
        ("lift_assist", "Lift assist", "83", "Lift assist"),
        ("grass_fire", "Field fire", "", "Field fire"),
    ],
)
def test_title(kind: str, nature: str, age: str, title: str) -> None:
    call = Call("a", "2026-01-02T15:00:00", "test", kind=kind, nature=nature, age=age)
    assert call.title == title


@needs_ffmpeg
async def test_alert_and_correction(rig: Rig) -> None:
    rig.fake.transcript = "EMS call for an 83 year old female who fell"
    details = DETAILS | {"kind": "medical", "card": "Falls", "address_sure": True}
    call = await run_call(rig, **details)
    assert call["title"] == "83 yo, Falls"
    assert "83 yo, Falls" in rig.fake.pushes[0][1]["title"]
    _, call = await rig.post(PATH, json={"age": "85"})
    assert (call["title"], call["corrected"]) == ("85 yo, Falls", {"age": "83"})
    assert (await rig.post(PATH, json={"age": "old"}))[0] == 400


@pytest.mark.parametrize(
    ("card", "corrected", "nature", "before"),
    [
        ("Falls", False, "Falls", "Fell at home"),
        ("unclear", False, "Fell at home", ""),
        ("Falls", True, "Fell at home", ""),
    ],
)
async def test_saved_calls_get_a_card(
    rig: Rig, card: str, corrected: bool, nature: str, before: str
) -> None:
    rig.fake.details = DETAILS | {"kind": "medical", "card": card}
    old = Call(STAMP, "2026-01-02T15:00:00", "test", status="done", kind="medical")
    old.transcript, old.nature = "An 83 year old fell", "Fell at home"
    old.units = "Medic 9"
    if corrected:
        old.corrected = {"nature": "x"}
    rig.pipeline.store.save(old)
    rig.pipeline.recover()
    rig.pipeline.catch_up()
    call = await rig.settle()
    assert (call["nature"], call["nature_before"]) == (nature, before)
    # Everything else stays, and nobody is alerted.
    assert (call["units"], call["age"], rig.fake.pushes) == ("Medic 9", "83", [])
