from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
import shutil
import subprocess
from typing import Any

import pytest

from fire_pages.calls import kind_from_words, risk_worth_showing
from fire_pages.listener import Listener
from fire_pages.pipeline import Settings, maps_url
from fire_pages.roads import match_address
from fire_pages.rules import DEFAULTS, RuleBook
from fire_pages.sources import FtrPage, SourceError
from fire_pages.store import Call, Store
from fire_pages.web import ftr_source

from .conftest import DETAILS, LINK, STAMP, Rig

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
needs_ocr = pytest.mark.skipif(not shutil.which("tesseract"), reason="needs tesseract")


@needs_ffmpeg
async def test_link_to_details(rig: Rig) -> None:
    status, call = await rig.post("/api/submit", json={"text": LINK})
    assert (status, call["status"]) == (200, "working")
    call = await rig.settle()
    assert call["status"] == "done"
    assert {k: call[k] for k in DETAILS} == DETAILS
    assert call["paged_at"] == "2026-01-02T15:30:45"
    assert call["maps_url"] == (
        "https://www.google.com/maps/search/"
        "?api=1&query=123+Example+Street%2C+Springfield%2C+IL"
    )
    assert rig.fake.downloads == [STAMP]
    assert rig.fake.wav[:4] == b"RIFF"
    assert len(rig.fake.wav) == pytest.approx(16044, abs=200)
    assert rig.fake.transcript in rig.fake.ai_body["instructions"]
    name, push = rig.fake.pushes[0]
    assert name == "phone"
    assert push["title"] == "3:30 PM Smoke alarm"
    assert push["data"]["url"] == call["maps_url"]
    assert push["data"]["push"] == {"interruption-level": "active"}
    assert rig.fake.lookups == ["123 Example Street, Springfield, IL"]
    assert call["miles"] == pytest.approx(6.91, abs=0.02)
    assert (call["risk"], call["rule"]) == ("none", "Every other call")
    assert "Check: House number" in push["message"]
    # Automations get no call details: events are kept in the recorder.
    assert rig.fake.fired == [
        (
            "fire_pages_page_ready",
            {
                "key": STAMP,
                "status": "done",
                "source": "FireTextResponse",
                "alert": "active",
            },
        )
    ]
    audio = await rig.client.get(f"/api/calls/{STAMP}/audio")
    assert audio.status == 200


@needs_ffmpeg
async def test_a_page_runs_once(rig: Rig) -> None:
    await rig.post("/api/submit", json={"text": LINK})
    await rig.post("/api/submit", json={"text": LINK})
    await rig.settle()
    await rig.post("/api/submit", json={"text": LINK})
    await rig.settle()
    assert rig.fake.downloads == [STAMP]
    assert len(rig.fake.pushes) == 1


@needs_ffmpeg
async def test_waits_for_the_upload(rig: Rig) -> None:
    rig.fake.missing = 2
    await rig.post("/api/submit", json={"text": f"PAGE CALL! {STAMP} #1"})
    assert (await rig.settle())["status"] == "done"
    assert rig.fake.downloads == [STAMP] * 3


async def test_missing_recording_then_retry(rig: Rig) -> None:
    rig.fake.missing = 3
    await rig.post("/api/submit", json={"text": LINK})
    call = await rig.settle()
    assert (call["status"], call["error"]) == (
        "failed",
        "The recording isn't on the server.",
    )
    assert rig.fake.downloads == [STAMP] * 3
    assert not rig.fake.pushes
    status, _ = await rig.post(f"/api/calls/{STAMP}/retry")
    assert status == 200
    await rig.settle()
    assert len(rig.fake.downloads) == 4


async def test_not_audio(rig: Rig) -> None:
    rig.fake.audio_type = "text/html"
    await rig.post("/api/submit", json={"text": LINK})
    assert "didn't return a recording" in (await rig.settle())["error"]


@needs_ffmpeg
@pytest.mark.parametrize("details", [None, "text", {"nature": 5}])
async def test_odd_ai_answers(rig: Rig, details: Any) -> None:
    rig.fake.details = details
    await rig.post("/api/submit", json={"text": LINK})
    call = await rig.settle()
    assert (call["status"], call["nature"]) == ("done", "")
    # The address comes from the transcript's own words, and is asked about.
    assert (call["address"], call["address_sure"]) == ("123 Example Street", False)
    assert call["needs"] == ["address_sure", "nature", "kind"]


@needs_ffmpeg
async def test_ai_failure_keeps_the_transcript(rig: Rig) -> None:
    rig.fake.ai_status = 500
    await rig.post("/api/submit", json={"text": LINK})
    call = await rig.settle()
    assert call["status"] == "done"
    assert call["transcript"] == rig.fake.transcript
    assert "couldn't be picked out" in call["error"]


@pytest.mark.parametrize("settings", [Settings(department="ftr000a")])
async def test_nothing_is_sent_until_speech_is_chosen(rig: Rig) -> None:
    await rig.post("/api/submit", json={"text": LINK})
    call = await rig.settle()
    assert "Recording saved" in call["error"]
    assert call["audio"] is True
    assert rig.fake.wav == b""
    body = await (await rig.client.get("/api/calls")).json()
    assert body["missing"] == ["speech_entity", "ai_entity"]


@needs_ffmpeg
async def test_shared_from_the_phone(rig: Rig) -> None:
    listener = Listener(rig.ha, rig.page.submit_text, retry=0.05)
    listener.start()
    try:
        async with asyncio.timeout(10):
            while "mobile_app.share" not in rig.fake.sockets:
                await asyncio.sleep(0.02)
            # Core restarts: the listener comes back by itself.
            await rig.fake.sockets.pop("mobile_app.share").close()
            while "mobile_app.share" not in rig.fake.sockets:
                await asyncio.sleep(0.02)
            ws = rig.fake.sockets["mobile_app.share"]
            for data in ({"text": "a recipe"}, {"url": "bad"}, {"text": LINK}):
                await ws.send_json({"type": "event", "event": {"data": data}})
            while not rig.pipeline.store.all():
                await asyncio.sleep(0.02)
        assert (await rig.settle())["status"] == "done"
    finally:
        await listener.stop()


def draw(text: Path, shot: Path, ink: str, paper: str, gap: int = 14) -> Path:
    """Draw a text file the way a phone would show it."""
    subprocess.run(
        [
            *("ffmpeg", "-v", "error", "-f", "lavfi"),
            *("-i", f"color=c={paper}:s=1206x900", "-frames:v", "1", "-vf"),
            f"drawtext=textfile={text}:expansion=none:fontsize=44:"
            f"fontcolor={ink}:x=60:y=80:line_spacing={gap}",
            str(shot),
        ],
        check=True,
    )
    return shot


@needs_ffmpeg
@needs_ocr
@pytest.mark.parametrize("colors", ["white@1:0x445566", "black@1:0xf2f2f2"])
async def test_screenshot(rig: Rig, tmp_path: Path, colors: str) -> None:
    ink, paper = colors.split(":")
    text = tmp_path / "text"
    text.write_text(
        f"PAGE AUDIO! {STAMP} http://\nftrpage.com/ftr000a/\n"
        "FTR000%20PAGE%20AUDIO%2001022026153\n045.mp3 #1 ..."
    )
    shot = draw(text, tmp_path / "shot.png", ink, paper)
    status, _ = await rig.post("/api/screenshot", data=shot.read_bytes())
    assert status == 200
    call = await rig.settle()
    assert (call["key"], call["page_number"]) == (STAMP, 1)


@needs_ffmpeg
@needs_ocr
async def test_history_screenshot(rig: Rig, tmp_path: Path) -> None:
    day = datetime.now() - timedelta(days=1)
    text = tmp_path / "text"
    text.write_text(
        f"{day:%B} {day.day}\n"
        + "\n".join(
            f"PAGE {row} #{number}            {time}"
            for row, number, time in (
                ("AUDIO", 3, "19:41:30"),
                ("CALL", 3, "19:40:51"),
                ("AUDIO", 2, "15:31:20"),
                ("CALL", 2, "15:30:45"),
                ("AUDIO", 1, "08:12:09"),
            )
        )
    )
    shot = draw(text, tmp_path / "shot.png", "white", "0x22262e", gap=60).read_bytes()
    status, answer = await rig.post("/api/screenshot", data=shot)
    where = f"page 1 on {day:%b} {day.day}"
    assert (status, answer) == (200, {"added": 2, "known": 0, "unread": [where]})
    await rig.settle()
    calls = rig.pipeline.store.all()
    assert [(c.page_number, c.status, c.quiet) for c in calls] == [
        (3, "done", True),
        (2, "done", True),
    ]
    # Exactly the names shown, oldest first, and no alert for old news.
    assert rig.fake.downloads == [f"{day:%m%d%Y}153045", f"{day:%m%d%Y}194051"]
    assert rig.fake.pushes == []
    status, answer = await rig.post("/api/screenshot", data=shot)
    assert (answer["added"], answer["known"]) == (0, 2)
    assert len(rig.fake.downloads) == 2


@needs_ffmpeg
async def test_a_new_page_in_the_list_alerts(rig: Rig) -> None:
    now = datetime.now() - timedelta(minutes=2)
    text = f"{now:%B} {now.day}\nPAGE CALL #1 {now:%H:%M:%S}"
    assert rig.page.submit_history([text])["added"] == 1
    assert (await rig.settle())["quiet"] is False
    assert len(rig.fake.pushes) == 1


async def test_history_without_a_usable_row(rig: Rig) -> None:
    with pytest.raises(SourceError, match="PAGE CALL row"):
        rig.page.submit_history(["PAGE AUDIO #1 08:12:09"])


def test_old_list_pages_are_not_waited_for() -> None:
    page = FtrPage("ftr000a", STAMP, listed=True)
    assert ftr_source(page)._waits == ()
    assert ftr_source(replace(page, listed=False))._waits


@needs_ffmpeg
async def test_not_a_picture(rig: Rig) -> None:
    status, body = await rig.post("/api/screenshot", data=b"nope")
    assert status == 400
    assert "Paste the link" in body["error"]


async def test_guards(rig: Rig) -> None:
    assert (await rig.client.post("/api/submit", json={"text": LINK})).status == 403
    assert (await rig.client.get("/api/calls/..%2Foptions/audio")).status == 404
    status, _ = await rig.post("/api/submit", json=["x"])
    assert status == 400
    page = await rig.client.get("/", headers={"X-Ingress-Path": "/api/x"})
    assert "/api/x" in await page.text()


def test_store(tmp_path: Path) -> None:
    store = Store(tmp_path / "calls")
    store.save(Call("old", "2025-01-01T00:00:00", "test"))
    store.save(Call("new", "2026-01-01T00:00:00", "test"))
    store.save_audio("old", b"x")
    (store.root / "bad.json").write_text("[]")
    assert [c.key for c in store.all()] == ["new", "old"]
    store.save_audio("new", b"xyz")
    assert store.audio_use() == (2, 4)
    # The days count from when the recording was saved, not from the page.
    now = datetime.now()
    assert store.prune_audio(7, now, lambda call: False) == 0
    later = now + timedelta(days=7, minutes=1)
    assert store.prune_audio(7, later, lambda call: call.key == "new") == 1
    assert store.audio("old") is None
    assert store.audio("new") is not None
    assert len(store.all()) == 2
    with pytest.raises(ValueError, match="bad call key"):
        store.get("../x")


def test_maps_url() -> None:
    assert maps_url(" ", "Springfield, IL") == ""
    assert "Springfield%2C+IL" not in maps_url("1 A St, Springfield", "Springfield, IL")
    assert maps_url("A & B", "").endswith("query=A+%26+B")


async def test_restart_marks_unfinished_calls(rig: Rig) -> None:
    rig.pipeline.store.save(Call(STAMP, "2026-01-02T15:30:45", "test"))
    rig.pipeline.recover()
    assert (await rig.settle())["status"] == "failed"


NEAR = (40.005, -89.0)  # about a third of a mile
GRASS = {"kind": "grass_fire", "nature": "Field fire", "address": "9 Test Road"}


async def run_call(rig: Rig, **details: Any) -> dict[str, Any]:
    rig.fake.details = details
    await rig.post("/api/submit", json={"text": LINK})
    return await rig.settle()


@needs_ffmpeg
@pytest.mark.parametrize("sure", [True, False])
async def test_near_home_is_critical_even_when_unsure(rig: Rig, sure: bool) -> None:
    rig.fake.points = [NEAR]
    call = await run_call(rig, **GRASS, address_sure=sure)
    assert (call["risk"], call["rule"]) == ("high", "Risk to my home")
    push = rig.fake.pushes[0][1]
    assert "NEAR HOME" in push["title"]
    assert push["data"]["push"]["sound"]["critical"] == 1
    assert push["data"]["url"].startswith("https://www.google.com/maps/")


@needs_ffmpeg
@pytest.mark.parametrize(
    "points", [[], [(40.1, -89.0), (40.2, -89.0)], [(30.0, -89.0)]]
)
async def test_unplaced_is_unknown_never_safe(
    rig: Rig, points: list[tuple[float, float]]
) -> None:
    """No match, two matches, or one hundreds of miles away."""
    rig.fake.points = points
    call = await run_call(rig, **GRASS, address_sure=True)
    assert (call["risk"], call["latitude"]) == ("unknown", None)
    level = rig.fake.pushes[0][1]["data"]["push"]["interruption-level"]
    assert level == "time-sensitive"


@needs_ffmpeg
async def test_misheard_address_far_away_is_unknown(rig: Rig) -> None:
    assert (await run_call(rig, **GRASS, address_sure=False))["risk"] == "unknown"


@needs_ffmpeg
async def test_plain_words_when_ai_is_down(rig: Rig) -> None:
    rig.fake.ai_status = 500
    rig.fake.transcript = "Mutual aid, field fire on Test Road"
    call = await run_call(rig)
    assert (call["kind"], call["risk"]) == ("grass_fire", "unknown")


@needs_ffmpeg
async def test_corrections(rig: Rig) -> None:
    call = await run_call(rig, **GRASS, address_sure=False)
    path = f"/api/calls/{STAMP}/correct"
    rig.fake.points = [NEAR]
    status, call = await rig.post(
        path, json={"address": "7 Test Road", "paged_at": "2026-01-02T15:31"}
    )
    assert status == 200
    assert rig.fake.lookups[-1] == "7 Test Road, Springfield, IL"
    assert (call["risk"], call["address_sure"]) == ("high", True)
    assert call["paged_at"] == "2026-01-02T15:31:00"
    assert call["corrected"]["address"] == "9 Test Road"
    assert "7+Test+Road" in call["maps_url"]
    # A place set by hand wins, opens in Google Maps, and can be undone.
    _, call = await rig.post(path, json={"point": [40.1, -89.0]})
    assert (call["risk"], call["latitude"]) == ("none", 40.1)
    assert call["maps_url"].endswith("query=40.1%2C-89.0")
    _, call = await rig.post(path, json={"point": None})
    assert (call["risk"], call["latitude"]) == ("high", NEAR[0])
    # Correcting never sends another alert.
    assert len(rig.fake.pushes) == 1
    for bad in ({"kind": "x"}, {"paged_at": "x"}, {"point": [999, 0]}, {"point": 3}):
        assert (await rig.post(path, json=bad))[0] == 400


@needs_ffmpeg
async def test_corrections_survive_a_retry(rig: Rig) -> None:
    rig.fake.missing = 3
    await run_call(rig, **GRASS)
    await rig.post(f"/api/calls/{STAMP}/correct", json={"address": "7 Test Road"})
    await rig.post(f"/api/calls/{STAMP}/retry")
    call = await rig.settle()
    assert (call["status"], call["address"]) == ("done", "7 Test Road")
    assert (call["nature"], call["address_sure"]) == ("Field fire", True)


@needs_ffmpeg
async def test_rules(rig: Rig, tmp_path: Path) -> None:
    rule = {"name": "My unit", "level": "critical", "words": "tanker 2"}
    near = {"name": "Close", "level": "critical", "within_miles": 1}
    quiet = {"name": "Rest", "level": "none"}
    status, body = await rig.post("/api/rules", json={"rules": [near, rule, quiet]})
    assert (status, len(body["rules"])) == (200, 3)
    assert RuleBook(tmp_path / "rules.json").rules[0].name == "Close"
    call = await run_call(rig, units="Tanker 2", kind="medical")
    assert call["rule"] == "My unit"
    await rig.post(f"/api/calls/{STAMP}/delete")
    call = await run_call(rig, units="Engine 1", kind="medical")
    assert (call["rule"], call["notified"]) == ("Rest", [])
    for bad in (
        "x",
        [1],
        [{"name": "", "level": "none"}],
        [{"name": "a", "level": "loud"}],
        [{"name": "a", "level": "none", "kinds": ["x"]}],
        [{"name": "a", "level": "none", "within_miles": -1}],
    ):
        assert (await rig.post("/api/rules", json={"rules": bad}))[0] == 400


def test_damaged_rules_use_the_defaults(tmp_path: Path) -> None:
    (tmp_path / "rules.json").write_text("{")
    assert RuleBook(tmp_path / "rules.json").rules == DEFAULTS


async def test_test_alert(rig: Rig) -> None:
    status, _ = await rig.post("/api/test", json={"level": "critical"})
    assert status == 200
    title = rig.fake.pushes[0][1]["title"]
    assert "test" in title
    assert (await rig.post("/api/test", json={"level": "none"}))[0] == 400


@needs_ffmpeg
@pytest.mark.parametrize(
    "settings",
    [Settings(department="ftr000a", speech_entity="stt.x", look_up_addresses=False)],
)
async def test_lookup_can_be_off(rig: Rig) -> None:
    rig.fake.transcript = "Structure fire"
    call = await run_call(rig)
    assert (call["risk"], rig.fake.lookups) == ("unknown", [])


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("EMS call, 80-year-old female", "medical"),
        ("smoke alarm activation", "fire_alarm"),
        ("two car accident with entrapment", "crash"),
        ("odor of gas in the house", "hazmat_gas"),
        ("structure fire", "structure_fire"),
        ("mumble", "unknown"),
    ],
)
def test_kind_from_words(text: str, kind: str) -> None:
    assert kind_from_words(text) == kind


ROADS = ["Smyth Road", "Schmidt Lane", "East Main Street", "Baer Road", "Bear Road"]


@pytest.mark.parametrize(
    ("heard", "expected"),
    [
        ("12 Smith Road", "12 Smyth Road"),
        ("12 Smithe Rd, Springfield", "12 Smyth Road, Springfield"),
        ("12 Main Street", None),  # exists as heard, direction or not
        ("12 Oak Street", None),  # nothing sounds like it
        ("12 Bare Road", None),  # two roads fit
        ("Smith Road and Main Street", None),  # no house number: left alone
        ("12 1st Street", None),
    ],
)
def test_match_by_sound(heard: str, expected: str | None) -> None:
    assert match_address(heard, ROADS) == expected


@needs_ffmpeg
async def test_road_matched_near_home(rig: Rig) -> None:
    rig.fake.roads = ROADS
    await rig.pipeline.refresh_roads()
    call = await run_call(rig, **GRASS | {"address": "9 Smith Road"}, address_sure=True)
    assert (call["address"], call["address_heard"]) == ("9 Smyth Road", "9 Smith Road")
    assert rig.fake.lookups == ["9 Smyth Road, Springfield, IL"]
    assert call["risk"] == "unknown"
    assert 'heard as "9 Smith Road"' in rig.fake.pushes[0][1]["message"]
    # Asked once, with coarse coordinates and nothing about the call.
    await rig.pipeline.refresh_roads()
    assert len(rig.fake.road_queries) == 1
    assert "40.00,-89.00" in rig.fake.road_queries[0]
    assert "Smith" not in rig.fake.road_queries[0]


@needs_ffmpeg
async def test_a_correction_teaches_the_road(rig: Rig) -> None:
    await run_call(rig, **GRASS | {"address": "9 Smith Road"}, address_sure=True)
    path = f"/api/calls/{STAMP}/correct"
    _, call = await rig.post(path, json={"address": "9 Smyth Road"})
    assert call["address_heard"] == ""
    later = STAMP.replace("153045", "163045")
    await rig.post("/api/submit", json={"text": f"PAGE AUDIO! {later}"})
    call = await rig.settle()
    assert (call["address"], call["address_heard"]) == ("9 Smyth Road", "9 Smith Road")


@needs_ffmpeg
@pytest.mark.parametrize(
    ("said", "level"),
    [
        ("First alarm, 123 Example Street", "critical"),
        ("Still alarm, upgraded to a first alarm", "critical"),
        ("First alarm, mutual aid is coming from Northville", "critical"),
        ("Mutual aid to Northville for a first alarm", "active"),
        ("Still alarm, 123 Example Street", "active"),
        ("Supervisory alarm, 123 Example Street", "active"),
    ],
)
async def test_first_alarm_is_critical(rig: Rig, said: str, level: str) -> None:
    rig.fake.transcript = said
    await run_call(rig)
    [(_, push)] = rig.fake.pushes
    assert push["data"]["push"]["interruption-level"] == level
    # Correcting a saved call never alerts.
    await rig.post(f"/api/calls/{STAMP}/correct", json={"alarm_type": "First Alarm"})
    assert len(rig.fake.pushes) == 1


@needs_ffmpeg
async def test_first_alarm_taken_for_medical_is_critical(rig: Rig) -> None:
    rig.fake.transcript = "First alarm, 123 Example Street, burned patient"
    call = await run_call(rig, kind="medical")
    assert (call["alarm_type"], call["rule"]) == ("", "First Alarm, not mutual aid")


def test_first_alarm_rule_joins_saved_rules_once(tmp_path: Path) -> None:
    path = tmp_path / "rules.json"
    path.write_text('[{"name": "Mine", "level": "none"}]')
    book = RuleBook(path)
    assert [rule.name for rule in book.rules] == ["First Alarm, not mutual aid", "Mine"]
    # Once removed by hand, it stays away.
    book.save(book.rules[1:])
    assert [rule.name for rule in RuleBook(path).rules] == ["Mine"]


@pytest.mark.parametrize(
    ("kind", "risk", "shown"),
    [
        ("grass_fire", "high", True),
        ("structure_fire", "watch", True),
        ("structure_fire", "none", False),
        ("medical", "none", False),
        # Can't be judged: said only when it could have been a risk.
        ("grass_fire", "unknown", True),
        ("unknown", "unknown", True),
        ("medical", "unknown", False),
    ],
)
def test_risk_on_the_card(kind: str, risk: str, *, shown: bool) -> None:
    assert risk_worth_showing(kind, risk) is shown
