"""Asking the AI to sort out a garbled page. All calls here are made up."""

from __future__ import annotations

from dataclasses import asdict, replace
from typing import Any

import pytest

from fire_pages import sorting
from fire_pages.ha import HomeAssistantError
from fire_pages.pipeline import Pipeline
from fire_pages.store import Call

from .conftest import STAMP, Rig, tone

GARBLED = "EMS call. 12 Smite Road for an AN 80 year old mail still to respond."
SAID = "EMS call. 12 Smith Road for an 80 year old male, Delta response."
ANSWER: dict[str, Any] = {
    "transcript": SAID,
    "address": "12 Smith Road",
    "kind": "medical",
    "card": "Falls",
    "severity": "Delta",
    "age": "80",
    "details": "Male.",
    "unsure": "",
    "guesses": "Delta could also be 'still to respond'.",
}


def saved(rig: Rig, **fields: Any) -> Call:
    """Save a garbled medical call with its recording."""
    call = Call(
        STAMP,
        "2026-01-02T15:30:45",
        "FireTextResponse",
        status="done",
        transcript=GARBLED,
        kind="medical",
        address="12 Smite Road",
        unsure="The road name.",
    )
    for name, value in fields.items():
        setattr(call, name, value)
    rig.pipeline.store.save(call)
    rig.pipeline.store.save_audio(STAMP, tone())
    rig.fake.details = ANSWER
    return call


async def ask(rig: Rig, **typed: str) -> tuple[int, Any]:
    """Press the button."""
    return await rig.post(f"/api/calls/{STAMP}/sort_out", json={"typed": typed})


def listening(pipeline: Pipeline) -> None:
    """Choose an AI task that can hear."""
    pipeline.settings = replace(pipeline.settings, listen_entity="ai_task.ears")


async def test_listens(rig: Rig) -> None:
    """It gets the recording and the first pass, and nothing is saved."""
    listening(rig.pipeline)
    before = asdict(saved(rig))
    status, body = await ask(rig)
    assert status == 200
    assert body["heard"] is True
    assert body["found"] == {
        "transcript": SAID,
        "address": "12 Smith Road",
        "kind": "medical",
        "nature": "Falls",
        "severity": "Delta",
        "age": "80",
        "details": "Male.",
        "unsure": "",
    }
    assert body["guesses"] == ANSWER["guesses"]
    sent = rig.fake.ai_body
    assert sent["entity_id"] == "ai_task.ears"
    assert sent["attachments"][0]["media_content_type"] == "audio/wav"
    assert rig.fake.lent[:4] == b"RIFF"
    for part in (GARBLED, "12 Smite Road", "The road name.", "Which level was said?"):
        assert part in sent["instructions"]
    # The recording is gone from the shared folder, and the call is as it was.
    assert not list(rig.pipeline.outbox.iterdir())
    after = rig.pipeline.store.get(STAMP)
    assert after is not None
    assert asdict(after) == before
    assert not rig.fake.pushes


async def test_reads_only(rig: Rig) -> None:
    """Without an AI that can hear, the recording stays here."""
    saved(rig)
    _, body = await ask(rig)
    assert body["heard"] is False
    assert rig.fake.ai_body["entity_id"] == "ai_task.test"
    assert "attachments" not in rig.fake.ai_body
    assert "can't hear the recording" in rig.fake.ai_body["instructions"]


async def test_recording_gone(rig: Rig) -> None:
    """An old call without its recording is read instead."""
    listening(rig.pipeline)
    saved(rig)
    path = rig.pipeline.store.audio(STAMP)
    assert path is not None
    path.unlink()
    _, body = await ask(rig)
    assert body["heard"] is False


async def test_failure_cleans_up(rig: Rig) -> None:
    """A failing AI leaves no recording behind, and says so calmly."""
    listening(rig.pipeline)
    saved(rig)
    rig.fake.ai_status = 500
    status, body = await ask(rig)
    assert (status, body["error"]) == (
        400,
        "The AI didn't answer. Try again in a moment.",
    )
    assert rig.fake.lent
    assert not list(rig.pipeline.outbox.iterdir())
    # One left by a crash goes at the next start.
    (rig.pipeline.outbox / "left.wav").write_bytes(b"x")
    rig.pipeline.recover()
    assert not rig.pipeline.outbox.exists()


async def test_knows_what_was_settled(rig: Rig) -> None:
    """What a person typed or saved is told apart from the first pass."""
    saved(rig, business="Oak Lodge", corrected={"business": ""})
    await ask(rig, room="9")
    first = rig.fake.ai_body["instructions"]
    settled = first[first.index('"confirmed by a person"') :]
    assert "Oak Lodge" in settled
    assert '"room": "9"' in settled
    assert "12 Smite Road" not in settled
    for bad in ({"typed": {"key": "x"}}, {"typed": {"room": 9}}, {}):
        status, _ = await rig.post(f"/api/calls/{STAMP}/sort_out", json=bad)
        assert status == 400


async def test_real_road(rig: Rig) -> None:
    """A road that only sounds like a real one becomes the real one."""
    saved(rig)
    rig.fake.details = ANSWER | {"address": "12 Exampel Street"}
    await rig.pipeline.refresh_roads()
    _, body = await ask(rig)
    assert body["found"]["address"] == "12 Example Street"


async def test_lost_address(rig: Rig, monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer that lost its address is asked for once more, and only once."""
    saved(rig)
    lost = {k: v for k, v in ANSWER.items() if k != "address"}
    answers: list[dict[str, Any] | None] = [lost, ANSWER, lost, {}, lost, None]

    async def answer(*_: Any, **__: Any) -> dict[str, Any]:
        if (reply := answers.pop(0)) is None:
            raise HomeAssistantError("busy")
        return reply

    monkeypatch.setattr(rig.pipeline, "_generate", answer)
    _, body = await ask(rig)
    assert body["found"]["address"] == "12 Smith Road"
    for _ in range(2):
        _, body = await ask(rig)
        assert "address" not in body["found"]
        assert body["found"]["transcript"] == SAID
    assert not answers


@pytest.mark.parametrize(
    ("note", "tidy"),
    [
        ("It was read as the town.;','details':", "It was read as the town."),
        ("Left as it was.\0 ,", "Left as it was."),
        ("Smith Rd. or Smite Rd., one of them", "Smith Rd. or Smite Rd., one of them"),
        ("Could be 'Oak St.'", "Could be 'Oak St.'"),
        (None, ""),
    ],
)
def test_tidy_note(note: Any, tidy: str) -> None:
    """Bits of the answer's format at the end are left out."""
    assert sorting.tidy_note(note) == tidy


async def test_no_ai(rig: Rig) -> None:
    """Without any AI task there is nothing to ask."""
    rig.pipeline.settings = replace(rig.pipeline.settings, ai_entity="")
    saved(rig)
    assert rig.pipeline.sorts == ""
    assert (await ask(rig))[0] == 400


@pytest.mark.parametrize(
    ("change", "gone"),
    [
        ({"severity": "Echo"}, "severity"),
        ({"severity": "No EMD"}, "severity"),
        ({"severity": "not said"}, "severity"),
        ({"age": "88"}, "age"),
        ({"age": "old"}, "age"),
        ({"address": "112 Smith Road"}, "address"),
        ({"card": "Not a card"}, "nature"),
        ({"kind": "unknown"}, "kind"),
        ({"alarm_type": "First Alarm"}, "alarm_type"),
    ],
)
def test_made_up_answers(change: dict[str, str], gone: str) -> None:
    """A number or level that isn't in the AI's own transcript is dropped."""
    assert gone not in sorting.checked(ANSWER | change, "medical")


def test_fire_call() -> None:
    """A fire call has a type and its own wording, and no level or age."""
    found = sorting.checked(
        {
            "transcript": "First alarm, 9 Oak St, house fire.",
            "kind": "structure_fire",
            "nature": "House fire",
            "alarm_type": "First Alarm",
            "severity": "Alpha",
            "age": "9",
            "address": "9 Oak St Apt 4",
        },
        "unknown",
    )
    assert found["nature"] == "House fire"
    assert found["alarm_type"] == "First Alarm"
    assert found["address"] == "9 Oak St"
    assert "severity" not in found
    assert "age" not in found


def test_nearest_first() -> None:
    """The likeliest street comes first."""
    assert sorting.numbers_in("12 Oak", "12 of 1530") == ["12", "1530"]
    streets = ["12 Oak St", "12 Smith Rd"]
    assert sorting.nearest_first(streets, "12 smite road")[0] == "12 Smith Rd"
