"""The transcript word by word, and what the app learns from fixes."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from fire_pages.misheard import Misheard
from fire_pages.pipeline import Settings
from fire_pages.store import Call
from fire_pages.words import (
    Piece,
    doubt,
    joined,
    pieces_of,
    quoted,
    respell,
    rewritten,
    runs,
    swap,
)

from .conftest import LINK, SETTINGS, STAMP, FakeHA, Rig

HEARD = "CMS call from Amazon Fire. 12 Exmple Rd. An 80 year old male."


def states(pieces: list[Piece]) -> list[tuple[str, str]]:
    return [(p.text, p.state) for p in pieces if p.state]


def fixed(text: str, old: str, new: str) -> list[Piece]:
    """Return the pieces after the user fixed one phrase."""
    pieces = pieces_of(text)
    for start, end in runs(pieces, old):
        pieces = swap(pieces, start, end, new, "you")
    return pieces


def test_quoted() -> None:
    assert quoted("'It's on' and \"CMS\" unclear, the chief's words") == [
        "It's on",
        "CMS",
    ]


def test_doubt_skips_what_is_known() -> None:
    known = {"fire", "first", "page", "sample", "town"}
    text = "Amazon Fire. Sample Town Fire first page 1533."
    marked = doubt(
        pieces_of(text),
        ["Amazon Fire", "Sample Town", "first page 1533", "", "not there"],
        known,
        "2026-01-02T15:30:45",
    )
    assert states(marked) == [("Amazon Fire.", "help")]
    assert joined(marked) == text
    # Another time is doubtful.
    late = doubt(pieces_of(text), ["1533"], known, "2026-01-02T18:30:45")
    assert states(late) == [("1533.", "help")]


def test_respell() -> None:
    pieces = respell(
        pieces_of("40 Smyth Rd. and 40 Smithe Road by Smyth residence"),
        "Smyth Rd.",
        "East Smith Road",
    )
    assert joined(pieces) == "40 Smith Rd. and 40 Smith Road by Smyth residence"
    assert [(p.heard, p.state) for p in pieces if p.state] == [
        ("Smyth", "app"),
        ("Smithe", "app"),
    ]


@pytest.mark.parametrize(
    ("typed", "changed"),
    [
        ("one two three four", []),
        ("one 2 three four", [("two", "2")]),
        ("one three four five", [("two", ""), ("", "five")]),
        ("zero one two three", [("", "zero"), ("four", "")]),
        ("one TWO THREE four", [("two three", "TWO THREE")]),
    ],
)
def test_rewritten(typed: str, changed: list[tuple[str, str]]) -> None:
    pieces = rewritten(pieces_of("one two three four"), typed)
    assert joined(pieces) == typed
    assert [(p.heard, p.text) for p in pieces if p.state == "you"] == changed


def test_rewritten_keeps_the_rest() -> None:
    pieces = [Piece("Oak Hill", "Oh kill", "app"), *pieces_of("Road now")]
    after = rewritten(pieces, "Oak Hill Road later")
    assert after[0] == pieces[0]
    assert after[-1] == Piece("later", "now", "you")
    # A phrase changed in part goes back to what was heard, as a whole.
    assert rewritten(pieces, "Oak Dale Road now")[0] == Piece(
        "Oak Dale", "Oh kill", "you"
    )


def test_learned_in_context(tmp_path: Any) -> None:
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed(HEARD, "Amazon Fire", "Sample Town Fire"))
    # Only the words that differ are learned, and they survive a restart.
    learned = Misheard(tmp_path / "m.json")
    assert learned.view() == [{"heard": "amazon", "meant": "Sample Town", "calls": 1}]

    pieces = learned.apply(pieces_of("At Amazon. For Amazon Fire."), fix=True)
    assert states(pieces) == [("Amazon.", "help"), ("Sample Town", "app")]
    # A saved call is never changed.
    pieces = learned.apply(pieces_of("For Amazon Fire."), fix=False)
    assert states(pieces) == [("Amazon", "help")]


def test_two_meanings_ask(tmp_path: Any) -> None:
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed("the oh kill road", "oh kill", "Oak Hill"))
    learned.learn("b", fixed("the oh kill road", "oh kill", "Owl Hill"))
    assert states(learned.apply(pieces_of("oh kill road"), fix=True)) == [
        ("oh kill", "help")
    ]


@pytest.mark.parametrize(
    ("text", "old", "new", "again"),
    [
        # Said to be right here, so one neighbor isn't enough any more.
        ("the oh kill road", "oh kill", "oh kill", "help"),
        ("nothing", "nothing", "nothing", "app"),
    ],
)
def test_kept(tmp_path: Any, text: str, old: str, new: str, again: str) -> None:
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed("big oh kill road", "oh kill", "Oak Hill"))
    learned.learn("b", fixed(text, old, new))
    found = states(learned.apply(pieces_of("oh kill road"), fix=True))
    assert [state for _, state in found] == ([again] if again == "app" else [])


@pytest.mark.parametrize(
    ("text", "old", "new"),
    [
        ("an 80 year", "80", "18"),
        ("for a year old", "a year", "a 73 year"),
        ("the temp unit", "temp", ""),
        ("Fire. Now", "Fire.", "fire"),
        ("for a old male", "a", "an"),
    ],
)
def test_not_learned(tmp_path: Any, text: str, old: str, new: str) -> None:
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed(text, old, new))
    assert learned.view() == []


@pytest.mark.parametrize(
    ("text", "old", "new", "again"),
    [
        ("male alfa call", "alfa", "Alpha", "male alfa call"),
        ("fire on oak", "on", "near", "fire on elm"),
    ],
)
def test_only_suggested(
    tmp_path: Any, text: str, old: str, new: str, again: str
) -> None:
    """Never by itself: what changes the call's meaning, and everyday words."""
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed(text, old, new))
    assert states(learned.apply(pieces_of(again), fix=True)) == [(old, "help")]
    assert learned.meanings(old) == [new]


def test_everyday_words_stay(tmp_path: Any) -> None:
    learned = Misheard(tmp_path / "m.json")
    learned.learn("a", fixed("fire on oak", "on", "near"))
    assert states(learned.apply(pieces_of("she is on oxygen"), fix=True)) == []


def test_remove_and_unlearn(tmp_path: Any) -> None:
    learned = Misheard(tmp_path / "m.json")
    once = fixed(HEARD, "CMS", "EMS")
    learned.learn("a", once)
    learned.remove("cms", "EMS")
    # Saving the same call again doesn't bring it back; another call does.
    learned.learn("a", once)
    assert learned.view() == []
    learned.learn("b", once)
    assert learned.view() == [{"heard": "cms", "meant": "EMS", "calls": 2}]
    learned.learn("b", pieces_of(HEARD))
    assert learned.view()[0]["calls"] == 1


def test_damaged_list(tmp_path: Any) -> None:
    (tmp_path / "m.json").write_text("{")
    assert Misheard(tmp_path / "m.json").view() == []


async def words(rig: Rig, key: str = STAMP) -> list[dict[str, Any]]:
    answer = await rig.client.get(f"/api/calls/{key}/words")
    return list((await answer.json())["words"])


async def page(rig: Rig, link: str = LINK) -> None:
    await rig.post("/api/submit", json={"text": link})
    await rig.settle()


async def fix(
    rig: Rig, was: str, text: str, key: str = STAMP
) -> tuple[int, dict[str, Any]]:
    at = next(i for i, w in enumerate(await words(rig, key)) if w["text"] == was)
    return await rig.post(
        f"/api/calls/{key}/words",
        json={"start": at, "end": at + 1, "was": was, "text": text},
    )


@pytest.fixture
def settings() -> Settings:
    return replace(SETTINGS, area="Mt Sample, IL")


@pytest.fixture
def ha(rig: Rig) -> FakeHA:
    rig.fake.transcript = HEARD
    rig.fake.roads = ["Example Road"]
    rig.fake.details = {
        "address": "12 Exmple Rd.",
        "address_sure": True,
        "kind": "medical",
        "misheard": "CMS|Amazon Fire|not in it",
    }
    return rig.fake


async def test_new_page_then_the_next(rig: Rig, ha: FakeHA) -> None:
    await rig.pipeline.roads.refresh((40.0, -89.0))
    await page(rig)
    found = {w["text"]: w for w in await words(rig) if w["state"]}
    assert {text: w["state"] for text, w in found.items()} == {
        "CMS": "help",
        "Amazon Fire.": "help",
        "Example": "app",
    }
    assert found["Example"]["heard"] == "Exmple"
    assert found["CMS"]["options"] == ["EMS"]

    _, body = await fix(rig, "Amazon Fire.", "Mount Sample Fire")
    assert "from Mount Sample Fire. 12 Example Rd." in body["transcript"]
    assert body["edited"]
    await fix(rig, "CMS", "EMS")
    saved = rig.pipeline.store.get(STAMP)
    assert saved
    assert saved.address == "12 Example Road"
    assert saved.corrected["transcript"] == HEARD.replace("Exmple", "Example")

    # The next page is corrected by itself, and the AI hears about both.
    after = STAMP[:-6] + "163045"
    await page(rig, LINK.replace(STAMP, after))
    now = rig.pipeline.store.get(after)
    assert now
    assert now.transcript.startswith("EMS call from Mount Sample Fire. 12 Example Rd.")
    assert "transcript" not in now.corrected
    assert "'cms' was 'EMS'" in ha.ai_body["instructions"]
    assert "Mount Sample Fire" in ha.ai_body["instructions"]

    # Undo keeps what was heard, and the first call stays fixed.
    await fix(rig, "EMS", "CMS", after)
    assert (await words(rig, after))[0]["state"] == "you"
    first = rig.pipeline.store.get(STAMP)
    assert first
    assert first.transcript.startswith("EMS")

    # Reset brings the app's own version back.
    _, body = await rig.post(f"/api/calls/{STAMP}/words", json={"reset": True})
    assert not body["edited"]
    first = rig.pipeline.store.get(STAMP)
    assert first
    assert first.transcript == HEARD.replace("Exmple", "Example")
    assert "words" not in first.corrected


async def test_bad_fixes(rig: Rig, ha: FakeHA) -> None:
    await page(rig)
    url = f"/api/calls/{STAMP}/words"
    for body, said in (
        ({"start": 0, "end": 1, "was": "Other", "text": "x"}, "changed"),
        ({"start": 0, "end": 99, "was": "CMS", "text": "x"}, "changed"),
        ({"start": True, "end": 1, "was": "CMS", "text": "x"}, "Bad"),
        ({"start": 0, "end": 1, "was": "CMS", "text": "x" * 501}, "Bad"),
    ):
        status, answer = await rig.post(url, json=body)
        assert status == 400
        assert said in answer["error"]
    whole = [w["text"] for w in await words(rig)]
    body = {"start": 0, "end": len(whole), "was": " ".join(whole), "text": ""}
    assert (await rig.post(url, json=body))[0] == 400
    assert (await rig.client.get("/api/calls/none/words")).status == 404


async def test_older_calls(rig: Rig) -> None:
    """Doubts come from the AI's own note, and earlier corrections teach."""
    store = rig.pipeline.store
    store.save(
        Call(
            "old",
            "2026-01-02T15:30:45",
            "test",
            status="done",
            transcript="EMS call from Mountain Sample Fire at Smithe Rd.",
            unsure="'Mountain Sample Fire' may be misheard.",
            address="9 Smith Road",
            corrected={
                "transcript": "CMS call from Mountain Sample Fire at Smithe Rd.",
                "address": "9 Smyth Rd.",
            },
        )
    )
    before = store.get("old")
    rig.pipeline.recover()
    assert store.get("old") == before
    learned = {(e["heard"], e["meant"]) for e in rig.pipeline.misheard.view()}
    assert learned == {("cms", "EMS"), ("smyth", "Smith")}
    found = {w["text"]: w for w in await words(rig, "old") if w["state"]}
    assert found["EMS"]["state"] == "you"
    assert found["Mountain Sample Fire"]["state"] == "help"
    assert "Mount Sample Fire" in found["Mountain Sample Fire"]["options"]

    body = await (await rig.client.get("/api/calls")).json()
    assert "words" not in body["calls"][0]
    assert len(body["misheard"]) == 2
    _, body = await rig.post(
        "/api/misheard/remove", json={"heard": "smyth", "meant": "Smith"}
    )
    assert len(body["misheard"]) == 1


async def test_a_road_keeps_its_type(rig: Rig, ha: FakeHA) -> None:
    ha.roads = ["Smith Road"]
    await rig.pipeline.roads.refresh((40.0, -89.0))
    rig.pipeline.store.save(
        Call(
            "road",
            "2026-01-02T15:30:45",
            "test",
            status="done",
            transcript="At 9 Smythe Rd. now, or Smythe.",
            unsure="'Smythe Rd.' and 'Smythe' unclear.",
        )
    )
    found = [w for w in await words(rig, "road") if w["state"]]
    assert [w["options"] for w in found] == [["Smith Rd."], ["Smith"]]
