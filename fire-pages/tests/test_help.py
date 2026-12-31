"""Asking for help, and the severity of medical calls."""

from __future__ import annotations

from typing import Any

import pytest

from fire_pages.calls import alarm_type_from_words, severity_from_words
from fire_pages.help import NO_SPEECH, needs
from fire_pages.roads import address_from_words
from fire_pages.store import Call

from .conftest import DETAILS, LINK, STAMP, Rig
from .test_app import needs_ffmpeg, run_call

MEDICAL = DETAILS | {"kind": "medical", "card": "Falls"}
PATH = f"/api/calls/{STAMP}/correct"


@pytest.mark.parametrize(
    ("said", "level"),
    [
        ("Room 4. Charlie response, 12 Example Street", "Charlie"),
        ("difficulty walking alpha call 12 Example Drive", "Alpha"),
        ("Alfa level response", "Alpha"),
        ("priority Echo", "Echo"),
        ("an omega-level call. Omega response.", "Omega"),
        ("Charlie response, correction, Delta response", ""),
        ("caller is Charlie, 12 Echo Lane", ""),
        ("EMS call for Example Fire", ""),
        ("Medical call, no EMD, 12 Example Street", "No EMD"),
        ("This one is uncoded.", "No EMD"),
        ("Not EMD'd at this time", "No EMD"),
        ("No E.M.D. on this", "No EMD"),
        ("No EMD yet, now a Delta response", "Delta"),
        ("No EMS on scene. No code.", ""),
    ],
)
def test_severity_only_as_said(said: str, level: str) -> None:
    assert severity_from_words(said) == level


@pytest.mark.parametrize(
    ("said", "address"),
    [
        ("Fire. 725 N Example circle It's going to be", "725 N Example circle"),
        ("call 12 Old Example Rd. on an 88 year old", "12 Old Example Rd"),
        ("Room 21 on the way, 88 year old male", ""),
        ("Medic 3, first page 0159.", ""),
    ],
)
def test_address_from_words(said: str, address: str) -> None:
    assert address_from_words(said) == address


@pytest.mark.parametrize(
    ("fields", "asked"),
    [
        ({}, []),
        ({"severity": ""}, ["severity"]),
        ({"severity": "No EMD"}, []),
        ({"severity": "", "checked": ["severity"]}, []),
        ({"severity": "", "kind": "lift_assist"}, []),
        ({"address": ""}, ["address"]),
        ({"address_sure": False}, ["address_sure"]),
        ({"latitude": None}, ["place"]),
        ({"latitude": None, "corrected": {"point": [None, None]}}, []),
        ({"nature": "", "kind": "unknown"}, ["nature", "kind"]),
        ({"nature": "", "checked": ["nature"]}, []),
        ({"nature": "Fell at home"}, ["nature"]),
        ({"nature": "Fell", "corrected": {"nature": ""}}, []),
        ({"status": "failed", "address": ""}, []),
        ({"status": "working", "address": ""}, []),
        (
            {"status": "failed", "error": NO_SPEECH, "address": "", "nature": ""},
            ["address", "nature"],
        ),
    ],
)
def test_needs(fields: dict[str, Any], asked: list[str]) -> None:
    whole: dict[str, Any] = {
        "status": "done",
        "address": "1 Example Street",
        "address_sure": True,
        "nature": "Falls",
        "kind": "medical",
        "severity": "Alpha",
        "latitude": 40.0,
    }
    call = Call("a", "2026-01-02T15:00:00", "test", **(whole | fields))
    assert needs(call, mapped=True) == asked
    if asked == ["place"]:
        assert needs(call, mapped=False) == []


@needs_ffmpeg
async def test_medical_severity(rig: Rig) -> None:
    rig.fake.transcript = "Bravo response, 123 Example Street"
    call = await run_call(rig, **MEDICAL, severity="Echo", address_sure=True)
    # The level that was said wins over one that only the AI came up with.
    assert (call["severity"], call["needs"]) == ("Bravo", [])
    assert "Severity: Bravo" in rig.fake.pushes[0][1]["message"]
    lookups = len(rig.fake.lookups)
    _, call = await rig.post(PATH, json={"severity": "Delta"})
    assert (call["severity"], call["corrected"]) == ("Delta", {"severity": "Bravo"})
    assert len(rig.fake.lookups) == lookups
    assert (await rig.post(PATH, json={"severity": "Zulu"}))[0] == 400
    _, call = await rig.post(PATH, json={"severity": "No EMD"})
    assert (call["severity"], call["needs"]) == ("No EMD", [])


@needs_ffmpeg
async def test_severity_is_never_made_up(rig: Rig) -> None:
    call = await run_call(rig, **MEDICAL, severity="Echo")
    assert call["severity"] == ""


@needs_ffmpeg
async def test_help_with_a_doubtful_address(rig: Rig) -> None:
    call = await run_call(rig, **MEDICAL, address_sure=False)
    assert (call["needs"], call["risk"]) == (
        ["address_sure", "severity"],
        "unknown",
    )
    assert "Open Fire Pages to help" in rig.fake.pushes[0][1]["message"]
    # "I can't tell" stops the question but leaves the doubt.
    _, call = await rig.post(PATH, json={"checked": ["address_sure", "severity"]})
    assert (call["needs"], call["address_sure"], call["risk"]) == ([], False, "unknown")
    _, call = await rig.post(PATH, json={"address_right": True})
    assert (call["address_sure"], call["risk"]) == (True, "none")
    assert (await rig.post(PATH, json={"checked": ["x"]}))[0] == 400
    assert (await rig.post(PATH, json={"checked": [[]]}))[0] == 400


@needs_ffmpeg
async def test_a_page_filled_in_by_ear(rig: Rig) -> None:
    rig.fake.transcript = ""
    await rig.post("/api/submit", json={"text": LINK})
    call = await rig.settle()
    assert (call["status"], call["error"]) == ("failed", NO_SPEECH)
    assert call["needs"] == ["address", "nature", "kind"]
    _, call = await rig.post(
        PATH, json={"address": "5 Test Road", "nature": "Fall", "kind": "medical"}
    )
    assert (call["status"], call["error"], call["needs"]) == ("done", "", ["severity"])


@needs_ffmpeg
async def test_an_empty_answer_is_asked_again(rig: Rig) -> None:
    asked = 0
    whole = rig.fake.details

    async def once_empty(transcript: str) -> dict[str, Any]:
        nonlocal asked
        asked += 1
        return {"kind": "medical", "address_sure": True} if asked == 1 else whole

    rig.pipeline._ask_ai = once_empty  # type: ignore[method-assign]
    await rig.post("/api/submit", json={"text": LINK})
    assert ((await rig.settle())["nature"], asked) == ("Smoke alarm", 2)


def test_older_calls_get_what_was_not_looked_for(rig: Rig) -> None:
    store = rig.pipeline.store
    said = "12 Example Avenue. Charlie response."
    old = Call("a", "2026-01-02T15:00:00", "test", status="done", transcript=said)
    old.kind = "medical"
    store.save(old)
    rig.pipeline.recover()
    call = store.get("a")
    assert call is not None
    assert (call.severity, call.address) == ("Charlie", "12 Example Avenue")
    assert call.address_sure is False
    assert "12+Example+Avenue" in call.maps_url


async def test_an_edited_transcript_is_kept(rig: Rig) -> None:
    call = Call("old", "2025-01-02T15:00:00", "test", status="done")
    call.transcript, call.details, call.unsure = "Amazing Fire", "Lift", "The name."
    rig.pipeline.store.save(call)
    path = "/api/calls/old/correct"
    _, seen = await rig.post(path, json={"transcript": "x" * 5000})
    assert not seen["reviewed"]
    _, seen = await rig.post(path, json={"transcript": "Main Fire", "reviewed": True})
    assert (seen["transcript"], seen["details"]) == ("Main Fire", "Lift")
    assert (seen["corrected"], seen["reviewed"]) == (
        {"transcript": "Amazing Fire"},
        True,
    )


@pytest.mark.parametrize(
    ("said", "name"),
    [
        ("Still alarm, 12 Example Street", "Still"),
        ("Main Fire, respond to a still at 12 Example Street", "Still"),
        ("Fire is still burning. Patient still breathing", ""),
        ("It is a still unconfirmed report", ""),
        ("a supervisory alarm", "Supervisory"),
        ("This is a 1st alarm response", "First Alarm"),
        ("Still alarm, now a first alarm", "First Alarm"),
        ("Still alarm, supervisory", ""),
        ("Smoke alarm, second alarm", ""),
    ],
)
def test_alarm_type_only_as_said(said: str, name: str) -> None:
    assert alarm_type_from_words(said) == name


@needs_ffmpeg
async def test_alarm_type(rig: Rig) -> None:
    rig.fake.transcript = "First alarm, 123 Example Street"
    call = await run_call(rig, alarm_type="Supervisory")
    # What was said wins, and it is in the alert.
    assert (call["alarm_type"], call["severity"]) == ("First Alarm", "")
    assert "Type: First Alarm" in rig.fake.pushes[0][1]["message"]
    _, call = await rig.post(PATH, json={"alarm_type": ""})
    assert call["alarm_type"] == ""
    assert call["corrected"] == {"alarm_type": "First Alarm"}
    assert (await rig.post(PATH, json={"alarm_type": "Box"}))[0] == 400


@needs_ffmpeg
async def test_a_medical_call_has_no_alarm_type(rig: Rig) -> None:
    rig.fake.transcript = "Supervisory, Bravo response, 123 Example Street"
    call = await run_call(rig, **MEDICAL)
    assert (call["alarm_type"], call["severity"]) == ("", "Bravo")


async def test_a_restart_leaves_an_edited_transcript_alone(rig: Rig) -> None:
    for key in ("mine", "heard"):
        call = Call(key, "2025-01-02T15:00:00", "test", status="done")
        call.kind, call.transcript = "fire_alarm", "Still alarm"
        call.corrected = {"transcript": "Steel alarm"} if key == "mine" else {}
        rig.pipeline.store.save(call)
    rig.pipeline.recover()
    found = {call.key: call.alarm_type for call in rig.pipeline.store.all()}
    assert found == {"mine": "", "heard": "Still"}
