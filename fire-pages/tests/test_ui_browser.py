"""Browser smoke test at phone and desktop size, light and dark."""

from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime, timedelta
import os
import re
from typing import Any

import pytest

from fire_pages.overture import box_around
from fire_pages.pipeline import maps_url
from fire_pages.prefs import Prefs
from fire_pages.store import Call
from fire_pages.words import pieces_of

from .conftest import DETAILS, LINK, STAMP, Rig, tone

playwright = pytest.importorskip("playwright.async_api")
SHOTS = os.environ.get("FIRE_PAGES_SCREENSHOTS")


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", [(390, 844), (1280, 800)])
async def test_page(  # noqa: PLR0915 - one walk through the whole page
    rig: Rig, scheme: str, size: tuple[int, int]
) -> None:
    details: dict[str, Any] = dict(DETAILS)
    store = rig.pipeline.store
    store.save(
        Call(
            STAMP,
            "2026-01-02T15:30:45",
            "FireTextResponse",
            status="done",
            page_number=2,
            transcript="Engine 1, Tanker 2, respond to <b>123</b> Example Street.",
            kind="fire_alarm",
            latitude=40.03,
            longitude=-89.02,
            miles=2.3,
            risk="none",
            risk_reason="Fire alarm, 2.3 miles from home.",
            maps_url=maps_url(DETAILS["address"], "Springfield, IL"),
            address_sure=True,
            **details,
        )
    )
    store.save_audio(STAMP, b"x")
    store.save(
        Call(
            "01012026080000",
            "2026-01-01T08:00:00",
            "FireTextResponse",
            status="failed",
            error="The recording isn't on the server.",
        )
    )
    store.save(
        Call(
            "01022026155200",
            "2026-01-02T15:52:00",
            "FireTextResponse",
            page_number=4,
            repeat_of=STAMP,
            status="done",
            nature="Smoke alarm",
            address="123 Example Street",
            address_sure=True,
            latitude=40.03,
            kind="fire_alarm",
        )
    )
    errors: list[Any] = []

    # Playwright can only attach to a real function, not a list method.
    def on_error(error: Any) -> None:
        errors.append(error)

    async def shoot(page: Any, name: str) -> None:
        if SHOTS:
            await page.screenshot(
                path=f"{SHOTS}/{name}-{size[0]}-{scheme}.png", full_page=name != "calls"
            )

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": size[0], "height": size[1]},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(8000)
        page.on("pageerror", on_error)
        # Map tiles come from the internet; the test stays offline.
        await page.route(
            "https://tile.openstreetmap.org/**", lambda route: route.abort()
        )

        async def main_page() -> None:
            """Saving ends at the top of the main page, with no call open."""
            await page.locator("#home").wait_for()
            assert not await page.locator("#page").is_visible()
            assert await page.evaluate("[scrollY, location.hash].join()") == "0,"

        await page.goto(str(rig.client.make_url("/")))
        link = page.get_by_role("link", name="Map: 123 Example Street")
        await link.wait_for()
        assert "google.com/maps" in await link.get_attribute("href")
        # Transcripts are shown as text, never as HTML.
        assert await page.locator("article b").count() == 0
        overflow = "document.documentElement.scrollWidth - innerWidth"
        assert await page.evaluate(overflow) <= 0
        await page.get_by_text("pages 1, 3 aren't in the app").wait_for()
        # No risk isn't worth a line.
        assert await page.locator(".risk").count() == 0
        await shoot(page, "calls")
        repeat = page.locator(".repeat")
        await repeat.get_by_text("Paged again:").click()
        await repeat.get_by_role("button", name="Correct").click()
        view = page.locator("#page")
        choice = view.get_by_label("This page is")
        assert await choice.input_value() == STAMP
        assert not await page.locator("#home").is_visible()
        assert await page.evaluate(overflow) <= 0
        # Back leaves everything as it was, also with the browser's own button.
        await view.get_by_role("button", name="Calls").click()
        await repeat.get_by_text("Paged again:").click()
        await repeat.get_by_role("button", name="Correct").click()
        await choice.wait_for()
        await page.go_back()
        await repeat.get_by_text("Paged again:").click()
        await repeat.get_by_role("button", name="Correct").click()
        await choice.select_option("")
        await view.get_by_role("button", name="Save", exact=True).click()
        await repeat.wait_for(state="detached")
        await page.locator("#call-01022026155200").wait_for()
        split = store.get("01022026155200")
        assert split is not None
        assert set(split.corrected) == {"repeat_of"}
        store.delete("01022026155200")
        kinds = (
            "medical",
            "grass_fire",
            "crash",
            "medical",
            "hazmat_gas",
            "lift_assist",
        )
        today = datetime.now()
        for i in range(24):
            paged = today - timedelta(days=1 + i * 14 + i % 5)
            paged = paged.replace(hour=(9 + i * 5) % 24, minute=5)
            if i == 1:
                day = f"{paged:%A}"
            store.save(
                Call(
                    f"sample{i}",
                    paged.isoformat(timespec="seconds"),
                    "test",
                    status="done",
                    kind=kinds[i * i % 6],
                    nature="Sample",
                    alarm_type="First Alarm" if i == 1 else "",
                    latitude=None if i == 5 else 40 + (i * 7 % 11 - 5) / 90,
                    longitude=None if i == 5 else -89 + (i * 5 % 13 - 6) / 80,
                )
            )
        await page.reload()
        await link.wait_for()
        # The samples lack details, so the app asks; that is tested below.
        await page.get_by_role("heading", name="need your help").wait_for()
        await page.get_by_role("button", name="History").click()
        await page.get_by_label("Period").select_option("0")
        await page.get_by_text("24 of 25 calls").wait_for()
        assert await page.locator("#chart path").count() > 5
        assert await page.locator("#map canvas").count() == 1
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "history")
        await page.locator("#group").select_option("Fire")
        assert await page.locator("#key span").count() == 1
        # The same filter picks a type, for the map and every graph.
        await page.locator("#group").select_option("First Alarm")
        await page.get_by_text("1 of 1 calls on the map").wait_for()
        await page.get_by_text("Only 1 call here").wait_for()
        spoken = [
            " ".join((await svg.get_attribute("aria-label") or "").split())
            for svg in await page.locator(".chart svg").all()
        ]
        assert spoken[:2] == [
            "Calls by time of day. 2 PM to 3 PM: 1",
            f"Calls by day of the week. {day}: 1",
        ]
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "history-few")

        await page.get_by_role("button", name="Alerts", exact=True).click()
        await page.get_by_text("When (nothing chosen means any)").first.click()
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "alerts")
        await page.get_by_role("button", name="Add rule").click()
        await page.get_by_label("Rule 1").fill("Mine")
        await page.get_by_role("button", name="Save alerts").click()
        await page.get_by_text("Saved.").wait_for()
        assert rig.pipeline.rules.rules[0].name == "Mine"

        await page.get_by_role("button", name="Settings").click()
        await page.get_by_text("recording uses").wait_for()
        days = page.get_by_label("Keep recordings for")
        assert await days.input_value() == "7"
        await days.fill("14")
        await page.get_by_label("A call is recent for").fill("90")
        await page.locator("#settings").get_by_role("button", name="Save").click()
        await page.locator("#settings-said").get_by_text("Saved.").wait_for()
        assert rig.pipeline.prefs.now == Prefs(audio_days=14, recent_minutes=90)
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "settings")

        await page.get_by_role("button", name="Calls", exact=True).click()
        article = page.locator(f"#call-{STAMP}")
        await article.get_by_role("button", name="Correct").click()
        await view.get_by_role("heading", name="Correct this call").wait_for()
        # The recording is on top and stays in reach while scrolling.
        await view.get_by_label("Page number that day").scroll_into_view_if_needed()
        box = await view.locator("audio").bounding_box()
        assert box
        assert 0 <= box["y"] < 40
        await view.get_by_text("Check:").wait_for(state="attached")
        await view.get_by_label("Nature", exact=True).fill("Corrected alarm")
        await view.get_by_role("button", name="Edit as text").click()
        await view.get_by_label("Transcript").fill("Engine 1 to Example Street.")
        await view.locator(".pick").click(position={"x": 100, "y": 150})
        # A call that isn't medical has a type instead of a severity.
        assert not await view.get_by_label("Severity").is_visible()
        types = view.get_by_role("group", name="Type").get_by_role("radio")
        assert await types.count() == 3
        await view.get_by_role("radio", name="First Alarm").click()
        assert await page.evaluate(overflow) <= 0
        assert await page.get_by_text("Units").count() == 0
        await shoot(page, "correct")
        await view.get_by_role("button", name="Save", exact=True).click()
        await page.get_by_role("heading", name="Corrected alarm").wait_for()
        await main_page()
        saved = store.get(STAMP)
        assert saved is not None
        assert set(saved.corrected) == {"nature", "point", "transcript", "alarm_type"}
        band = "e => getComputedStyle(e.querySelector('.band')).backgroundColor"
        assert await article.evaluate(band) == "rgb(198, 40, 40)"
        assert saved.transcript == "Engine 1 to Example Street."
        # The doubts are settled, on the list too.
        assert await article.get_by_text("Check:").count() == 0

        # Only the edited transcript is shown, and the original can come back.
        await article.get_by_role("button", name="Correct").click()
        original = "Engine 1, Tanker 2, respond to <b>123</b> Example Street."
        words = view.locator(".words")
        reset = view.get_by_role("button", name="Reset", exact=True)
        await reset.wait_for()
        # What was removed stays, struck through, so a tap can bring it back.
        assert await words.locator(".gone").all_inner_texts() == ["<b>123</b>"]
        await shoot(page, "reset")
        await reset.click()
        await reset.wait_for(state="hidden")
        assert " ".join((await words.inner_text()).split()) == original
        await view.get_by_role("button", name="Save", exact=True).click()
        await article.wait_for()
        saved = store.get(STAMP)
        assert saved is not None
        assert saved.transcript == original

        for call in store.all():
            if call.key != STAMP:
                store.delete(call.key)
        for i, (nature, sure) in enumerate((("Fall", False), ("", True))):
            store.save(
                Call(
                    f"help{i}",
                    f"2026-01-0{4 - i}T10:00:00",
                    "test",
                    status="done",
                    kind="medical",
                    severity="Charlie",
                    transcript="12 Exmple Road, Charlie response.",
                    age="83",
                    nature=nature,
                    address="12 Exmple Road",
                    address_sure=sure,
                    latitude=40.0,
                    longitude=-89.0,
                )
            )
        store.save_audio("help0", b"x")
        known = Call("known", "2025-06-01T10:00:00", "test", status="done")
        known.business, known.address = "Example Care Home", "14 Example Road"
        known.nature, known.kind, known.address_sure = "Falls", "medical", True
        known.checked = ["severity"]
        known.latitude, known.longitude = 40.0, -89.0
        known.maps_url = "https://www.google.com/maps/search/?api=1&query=40.0%2C-89.0"
        store.save(known)
        await page.reload()
        await page.get_by_role("heading", name="2 pages need your help").wait_for()
        # The list shows the chosen level only.
        listed = page.locator("#call-help1")
        assert await listed.locator(".badge").all_inner_texts() == ["Charlie"]
        assert await listed.get_by_text("Echo").count() == 0
        # A call wears its level's color; one without a level is plain.
        color = "e => getComputedStyle(e.querySelector('.band')).backgroundColor"
        assert await listed.evaluate(color) == "rgb(191, 76, 0)"
        plain = page.locator("#call-known")
        assert await plain.evaluate(color) == "rgba(0, 0, 0, 0)"
        # A known business is named once, above its address.
        row = plain.get_by_role("link", name="Map: Example Care Home, 14 Example Road")
        assert await row.locator(".place").inner_text() == (
            "Example Care Home\n14 Example Road"
        )
        assert await plain.get_by_text("Business").count() == 0
        wordy = page.locator("#call-help0")
        await wordy.get_by_role("heading", name="83 yo, Medical call").wait_for()
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "help-list")
        await page.get_by_role("button", name="Start").click()
        await view.get_by_text("Is the address right?").wait_for()
        await view.get_by_text("Call 1 of 2").wait_for()
        bar = view.get_by_role("progressbar")
        assert await bar.locator(".past").count() == 0
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "help")
        # Tapping the chosen level clears it; typing survives a reload.
        await view.get_by_label("Charlie").click()
        assert not await view.get_by_label("Charlie").is_checked()
        await view.get_by_label("Delta").click()
        # Wording from before the cards stays until a card is chosen.
        card = view.get_by_label("Nature (MPDS card)")
        assert await card.input_value() == "Fall"
        await card.select_option("Falls")
        await view.get_by_label("Cross streets").fill("Oak and Elm")
        assert not await view.get_by_label("Mutual aid to").is_visible()
        await view.get_by_label("Mutual aid", exact=True).check()
        await view.get_by_label("Mutual aid to").select_option("Not in this list…")
        await view.get_by_label("Name of the department").fill("Northville")
        await page.reload()
        await view.get_by_text("It isn't saved yet").wait_for()
        assert await view.get_by_label("Cross streets").input_value() == "Oak and Elm"
        typed = view.get_by_label("Name of the department")
        assert await typed.input_value() == "Northville"
        assert await view.get_by_label("Delta").is_checked()
        business = view.get_by_label("Business or building")
        await business.fill("exam")
        choice = view.get_by_role("button", name="Example Care Home")
        await choice.wait_for()
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "suggest")
        await choice.click()
        assert await view.get_by_label("Address").first.input_value()
        assert await business.input_value() == "Example Care Home"
        assert await view.get_by_label("this address is right").is_checked()
        assert not await choice.is_visible()
        await view.get_by_role("button", name="Save", exact=True).click()
        await view.get_by_text("What happened?").last.wait_for()
        await view.get_by_text("This is the next page that needs help").wait_for()
        for _ in range(2):  # the bar survives a reload
            await view.get_by_text("Call 2 of 2").wait_for()
            assert await bar.locator(".past").count() == 1
            assert await bar.locator("i").count() == 2
            await page.reload()
        await view.get_by_label("Page number that day").scroll_into_view_if_needed()
        top = await bar.bounding_box()
        assert top
        assert 0 <= top["y"] < 40
        await page.evaluate("scrollTo(0, 0)")
        await shoot(page, "progress")
        await view.get_by_label("Details").fill("Typed by hand")
        await view.get_by_label("Echo").click()
        # A department typed once is in the list for the next call.
        await view.get_by_label("Mutual aid", exact=True).check()
        await view.get_by_label("Mutual aid to").select_option("Northville")
        assert not await view.get_by_label("Name of the department").is_visible()
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "aid")
        await view.get_by_role("button", name="I can't tell").click()
        await article.wait_for()
        first, second = store.get("help0"), store.get("help1")
        assert first
        assert second
        assert (first.address_sure, first.severity) == (True, "Delta")
        assert (first.business, first.address) == (
            "Example Care Home",
            "14 Example Rd",
        )
        assert (first.cross_streets, first.nature) == ("Oak and Elm", "Falls")
        assert first.corrected["nature"] == "Fall"
        assert (second.nature, second.severity) == ("", "Echo")
        assert second.details == "Typed by hand"
        assert (first.aid_to, second.aid_to) == ("Northville", "Northville")
        await main_page()  # after the last page of the walkthrough
        await listed.get_by_text("To Northville").wait_for()
        # What a save replaced can be put back.
        await page.locator("#call-help1").get_by_role("button", name="Correct").click()
        await view.get_by_label("Address").first.fill("15 Example Road")
        await view.get_by_role("button", name="Save", exact=True).click()
        await page.locator("#call-help1").get_by_role("button", name="Correct").click()
        await view.get_by_role("button", name="Put back 12 Exmple Rd").click()
        assert await view.get_by_label("Address").first.input_value() == "12 Exmple Rd"
        await shoot(page, "put-back")
        await view.get_by_role("button", name="Save", exact=True).click()
        await main_page()
        await article.wait_for()
        assert not await page.get_by_text("need your help").is_visible()

        await page.get_by_label("Paste the alert").fill(
            LINK.replace("ftr000a", "ftr111b")
        )
        await page.get_by_role("button", name="Transcribe").click()
        await page.get_by_text("isn't from your department's folder").wait_for()
        answers = [
            {"added": 3, "known": 1, "unread": ["page 1 on Jan 1"]},
            {"added": 1, "known": 0, "unread": []},
        ]
        await page.route(
            "**/api/screenshot", lambda route: route.fulfill(json=answers.pop(0))
        )
        picture = {"name": "a.png", "mimeType": "image/png", "buffer": b"x"}
        await page.get_by_label("Choose screenshots").set_input_files([picture] * 2)
        await page.get_by_text(
            "Getting 4 pages. 1 page already in the app. "
            "Not clear in the picture: page 1 on Jan 1."
        ).wait_for()
        assert await page.evaluate(overflow) <= 0
        await shoot(page, "list")
        await article.get_by_role("button", name="Delete").click()
        await page.get_by_role("button", name="Tap again to delete").click()
        await article.wait_for(state="detached")
        await browser.close()
    assert not errors
    assert store.get(STAMP) is None


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_repeat_patient(rig: Rig, scheme: str) -> None:
    """The room shows with the address, and correcting it clears the flag."""
    store = rig.pipeline.store
    for key, day, nature in (
        ("old", "2025-12-03", "Falls"),
        ("new", "2026-01-02", "Sick Person"),
    ):
        store.save(
            Call(
                key,
                f"{day}T15:00:00",
                "test",
                status="done",
                kind="medical",
                nature=nature,
                severity="Alpha",
                age="83",
                business="Example Care Home",
                address="12 Example Street",
                address_sure=True,
                room="29",
                latitude=40.03,
                longitude=-89.02,
                maps_url=maps_url("12 Example Street", "Springfield, IL"),
            )
        )
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(8000)
        await page.route(
            "https://tile.openstreetmap.org/**", lambda route: route.abort()
        )
        await page.goto(str(rig.client.make_url("/")))
        new = page.locator("#call-new")
        await new.get_by_text("12 Example Street, Room 29").wait_for()
        await new.get_by_text("Possible repeat patient").wait_for()
        await new.get_by_text("83 yo, Falls").wait_for()
        flags = page.get_by_text("Possible repeat patient")
        assert await flags.count() == 1
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/patient-390-{scheme}.png")
        await new.get_by_role("button", name="Correct").click()
        room = page.locator("#page").get_by_label("Room")
        assert await room.input_value() == "29"
        await room.fill("room 27")
        await page.get_by_role("button", name="Save", exact=True).click()
        await new.get_by_text("12 Example St, Room 27").wait_for()
        assert await flags.count() == 0
        await browser.close()


async def test_risk_and_place(rig: Rig) -> None:
    """Only a possible risk shows. A call that isn't on the map says so."""
    for kind, risk in (
        ("grass_fire", "high"),
        ("structure_fire", "unknown"),
        ("medical", "unknown"),
        ("vehicle_fire", "none"),
    ):
        rig.pipeline.store.save(
            Call(
                kind,
                "2026-01-02T15:30:45",
                "test",
                status="done",
                kind=kind,
                risk=risk,
                address="5 Test Road" if kind == "medical" else "",
                maps_url="https://maps.test" if kind == "medical" else "",
            )
        )
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page()
        await page.goto(str(rig.client.make_url("/")))
        lines = page.locator(".risk")
        await lines.first.wait_for()
        assert [t.strip() for t in await lines.all_inner_texts()] == [
            "Possible risk to home"
        ]
        # None of these has a place; one has an address all the same.
        unknown = page.get_by_text("Unknown location", exact=True)
        assert await unknown.count() == 4
        assert await page.get_by_role("link", name="Map: 5 Test Road").count() == 1
        if SHOTS:
            await page.set_viewport_size({"width": 390, "height": 1700})
            await page.screenshot(path=f"{SHOTS}/unknown.png")
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [390, 1280])
async def test_quick_stats(rig: Rig, scheme: str, width: int) -> None:
    """Three tiles in one row, right on a phone in another time zone."""
    store = rig.pipeline.store

    def save(key: str, ago: timedelta, **fields: Any) -> None:
        at = (datetime.now() - ago).isoformat(timespec="seconds")
        store.save(Call(key, at, "test", status="done", **fields))

    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": width, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
            timezone_id="Asia/Tokyo",
        )
        page.set_default_timeout(8000)
        tiles = page.locator(".stat")

        async def look(name: str) -> list[str]:
            await page.goto(str(rig.client.make_url("/")))
            await tiles.first.wait_for()
            tops = {(await tile.bounding_box())["y"] for tile in await tiles.all()}
            assert len(tops) == 1
            # Nothing wraps or spills over, so the numbers line up.
            assert await tiles.evaluate_all(
                "all => all.every(t => t.scrollWidth <= t.clientWidth)"
            )
            assert await page.evaluate("document.body.scrollWidth <= innerWidth")
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{width}-{scheme}.png")
            return [
                " | ".join(filter(None, (await t.inner_text()).split("\n")))
                for t in await tiles.all()
            ]

        save("a", timedelta(hours=13, minutes=55), kind="medical", severity="Delta")
        texts = await look("stats-new")
        assert texts == [
            "13h | Last call | Delta",
            "None | First Alarm",
            "1 | Past 7 days",
        ]
        assert await page.locator(".stat i").count() == 1

        save("b", timedelta(minutes=4), kind="fire_alarm", alarm_type="Still")
        save(
            "c",
            timedelta(days=12),
            kind="structure_fire",
            alarm_type="First Alarm",
            mutual_aid=True,
        )
        for i in range(8):
            save(f"old{i}", timedelta(days=9 + 5 * i), kind="lift_assist")
        for i in range(4):
            save(f"new{i}", timedelta(days=1 + i), kind="lift_assist")
        texts = await look("stats")
        assert texts == [
            "4m | Last call | Still",
            "12d | First Alarm | Mutual aid",
            "6 | Past 7 days | Busier",
        ]
        assert await page.locator(".stat i").count() == 3
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_tap_to_fix(  # noqa: PLR0915 - one walk from a fix to the next page
    rig: Rig, scheme: str
) -> None:
    """Fix one word at a time; the next page then comes out right."""
    store = rig.pipeline.store
    heard = (
        "CMS call from Amazon Fire. 12 Example Rd. Go for a 80 year old "
        "male who fell. Alpha, 12 Example Rd. EMS call from Amazon "
        "Fire first page 1530."
    )
    store.save(
        Call(
            STAMP,
            "2026-01-02T15:30:45",
            "test",
            status="done",
            kind="medical",
            nature="Falls",
            severity="Alpha",
            age="80",
            latitude=40.0,
            longitude=-89.0,
            transcript=heard,
            address="12 Example Road",
            address_sure=True,
            unsure="'CMS' and 'Amazon Fire' may be misheard.",
        )
    )
    store.save_audio(STAMP, tone())
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(8000)

        async def shoot(name: str) -> None:
            assert await page.evaluate("document.body.scrollWidth <= innerWidth")
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{scheme}.png")

        await page.goto(f"{rig.client.make_url('/')}#correct-{STAMP}")
        words = page.locator(".words")
        asks = words.locator(".help")
        await asks.first.wait_for()
        assert await asks.all_inner_texts() == ["CMS", "Amazon Fire.", "Amazon Fire"]

        # A suggestion takes one tap.
        await asks.first.click()
        await page.get_by_role("button", name="Play near here").click()
        await shoot("tap-to-fix")
        await words.get_by_role("button", name="EMS", exact=True).first.click()
        await page.get_by_text("Saved.").wait_for()
        assert await asks.count() == 2

        # Typing works by keyboard too, and Enter saves the word, not the call.
        await asks.first.press("Enter")
        await page.get_by_label("What was said").fill("Sample Fire")
        await page.get_by_label("What was said").press("Enter")
        await asks.nth(1).wait_for(state="detached")
        assert await page.get_by_role("heading", name="Correct this call").is_visible()

        # The same words later in the page now have the fix as a suggestion.
        await asks.first.click()
        await words.get_by_role("button", name="Sample Fire", exact=True).wait_for()
        await page.get_by_role("button", name="It's right").click()
        await asks.first.wait_for(state="detached")

        # A word can take its neighbor along.
        await words.get_by_role("button", name="for", exact=True).click()
        await page.get_by_role("button", name="+ Word after").click()
        assert await page.get_by_label("What was said").input_value() == "for a"
        await page.get_by_label("What was said").fill("for an")
        await words.get_by_role("button", name="Save", exact=True).click()
        await words.get_by_role("button", name="for an", exact=True).wait_for()
        saved = store.get(STAMP)
        assert saved is not None
        assert saved.transcript.startswith("EMS call from Sample Fire. 12")
        assert "Go for an 80 year" in saved.transcript
        assert not saved.reviewed

        new = dataclasses.replace(
            saved, key="new", paged_at="2026-01-03T15:30:45", corrected={}, unsure=""
        )
        again = "CMS call from Amazon Fire, 12 Example Rd. A truck from Amazon."
        rig.pipeline._write(
            new, rig.pipeline.misheard.apply(pieces_of(again), fix=True)
        )
        store.save(new)
        await page.goto(f"{rig.client.make_url('/')}#correct-new")
        await page.reload()
        fixed = words.locator(".app")
        await fixed.first.wait_for()
        await shoot("app-corrected")
        assert await fixed.all_inner_texts() == ["EMS", "Sample"]
        assert await asks.all_inner_texts() == ["Amazon."]
        await fixed.first.click()
        await page.get_by_text("Heard: CMS").wait_for()
        await page.get_by_role("button", name="Undo").click()
        await words.get_by_role("button", name="CMS", exact=True).wait_for()

        await page.get_by_role("button", name="Calls").first.click()
        await page.get_by_role("button", name="Settings").click()
        listed = page.locator("#misheard li")
        before = await listed.count()
        await listed.first.scroll_into_view_if_needed()
        await shoot("misheard")
        await listed.first.get_by_role("button").click()
        await listed.nth(before - 1).wait_for(state="detached")
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_look_up_address(  # noqa: PLR0915 - one walk over every answer
    rig: Rig, scheme: str
) -> None:
    """A changed address is looked up before the page closes."""
    rig.fake.points = []
    rig.pipeline.addresses._save(
        box_around((40.0, -89.0)),
        [
            ["400 Test Rd", ["Springfield"], 40.02, -89.0],
            ["420 Test Rd", ["Springfield"], 40.021, -89.0],
            ["7 N Example St", ["Springfield"], 40.03, -89.0],
            ["7 S Example St", ["Springfield"], 40.031, -89.0],
        ],
        [],
    )
    store = rig.pipeline.store
    store.save(
        Call(
            STAMP,
            "2026-01-02T15:30:45",
            "test",
            status="done",
            kind="medical",
            nature="Falls",
            severity="Alpha",
            transcript="Falls at 400 Tess Rd.",
            address="400 Tess Rd",
            address_sure=True,
            reviewed=True,
            checked=["place"],
        )
    )
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(8000)

        async def shoot(name: str) -> None:
            assert await page.evaluate("document.body.scrollWidth <= innerWidth")
            if SHOTS:
                await status.scroll_into_view_if_needed()
                await page.screenshot(path=f"{SHOTS}/{name}-{scheme}.png")

        url = f"{rig.client.make_url('/')}#correct-{STAMP}"
        await page.goto(url)
        address = page.get_by_label("Address", exact=True)
        status = page.locator(".spot")
        closest = page.locator(".closest button")

        # A word fixed in the transcript reaches the address and the map.
        await page.locator(".words").get_by_role("button", name="Tess").click()
        await page.get_by_label("What was said").fill("Test")
        await page.get_by_label("What was said").press("Enter")
        await page.get_by_text("On the map").wait_for()
        assert await address.input_value() == "400 Test Rd"
        await shoot("look-up-found")

        # Two places fit, so Save first shows both. One tap settles it.
        await address.fill("7 Example St")
        await page.get_by_role("button", name="Save", exact=True).click()
        await page.get_by_text("could be more than one place").wait_for()
        await closest.nth(1).wait_for()
        assert await page.get_by_role("button", name="Save without a place").count()
        await shoot("look-up-several")
        await closest.first.click()
        assert await address.input_value() == "7 N Example St"

        # Another number is only a landmark: the address stays.
        await address.fill("410 Test Rd")
        await address.press("Tab")
        await page.get_by_text("isn't on the map").wait_for()
        await shoot("look-up-near")
        await closest.first.click()
        await page.get_by_text("Set to near 400 Test Rd").wait_for()
        await page.get_by_role("button", name="Save", exact=True).click()
        await page.get_by_role("heading", name="Correct this call").wait_for(
            state="detached"
        )
        saved = store.get(STAMP)
        assert saved is not None
        assert (saved.address, saved.latitude) == ("410 Test Rd", 40.02)

        # An address that nothing is close to can still be saved, on the second tap.
        await page.goto(url)
        await page.reload()
        await address.fill("1 Nowhere Rd")
        # However slow the press, the answer shows first and nothing is saved.
        await page.get_by_role("button", name="Save", exact=True).click(delay=600)
        await page.wait_for_timeout(300)
        waiting = store.get(STAMP)
        assert waiting is not None
        assert waiting.address == "410 Test Rd"
        await page.get_by_role("button", name="Save without a place").click()
        await page.get_by_role("heading", name="Correct this call").wait_for(
            state="detached"
        )
        saved = store.get(STAMP)
        assert saved is not None
        assert (saved.address, saved.latitude) == ("1 Nowhere Rd", None)
        assert rig.pipeline.needs(saved) == []
        assert not rig.fake.pushes
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_no_emd(rig: Rig, scheme: str) -> None:
    """One box under the levels: it and the levels clear each other."""
    store = rig.pipeline.store
    store.save(
        Call(
            STAMP,
            "2026-01-02T15:30:45",
            "test",
            status="done",
            kind="medical",
            nature="Falls",
            address="",
            corrected={"point": [None, None]},
            latitude=40.0,
            longitude=-89.0,
        )
    )
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(8000)

        async def shoot(name: str) -> None:
            assert await page.evaluate("document.body.scrollWidth <= innerWidth")
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{scheme}.png")

        await page.goto(f"{rig.client.make_url('/')}#correct-{STAMP}")
        box = page.get_by_label("Uncoded / No EMD")
        alpha = page.get_by_label("Alpha", exact=True)
        await alpha.wait_for()
        assert not await box.is_checked()
        # Neither was heard, so the app asks.
        await page.locator(".asked .ask", has_text="Which level").wait_for()
        await box.click()
        assert (await box.is_checked(), await alpha.is_checked()) == (True, False)
        await alpha.click()
        assert (await box.is_checked(), await alpha.is_checked()) == (False, True)
        await box.click()
        await box.click()
        assert not await box.is_checked()
        await box.click()
        await page.reload()  # what was ticked is kept
        await page.get_by_text("It isn't saved yet").wait_for()
        assert (await box.is_checked(), await alpha.is_checked()) == (True, False)
        await box.scroll_into_view_if_needed()
        await shoot("no-emd")
        await page.get_by_role("button", name="Save", exact=True).click()
        card = page.locator(f"#call-{STAMP}")
        await card.get_by_text("No EMD", exact=True).wait_for()
        # The call stays in neutral colors.
        assert await card.get_attribute("class") == "card"
        await shoot("no-emd-card")
        saved = store.get(STAMP)
        assert saved is not None
        assert saved.severity == "No EMD"
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_sort_out(rig: Rig, scheme: str) -> None:
    """The AI fills the form in as a draft, and Save keeps it."""
    rig.pipeline.settings = dataclasses.replace(
        rig.pipeline.settings, listen_entity="ai_task.ears"
    )
    store = rig.pipeline.store
    heard = "EMS call. 12 Smite Road for an AN 80 year old mail still to respond."
    said = "EMS call. 12 Smith Road for an 80 year old male, Delta response."
    store.save(
        Call(
            STAMP,
            "2026-01-02T15:30:45",
            "test",
            status="done",
            kind="medical",
            address="12 Smite Road",
            transcript=heard,
            business="Oak Lodge",
            corrected={"business": ""},
        )
    )
    store.save_audio(STAMP, tone())
    rig.fake.details = {
        "transcript": said,
        "kind": "medical",
        "card": "Falls",
        "severity": "Delta",
        "age": "80",
        "address": "12 Smith Road",
        "business": "Oak Lot",
        "room": "4",
        "unsure": "",
        "guesses": "Delta was heard as 'still to'.",
    }
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(4000)
        await page.route(
            "https://tile.openstreetmap.org/**", lambda route: route.abort()
        )
        await page.goto(f"{rig.client.make_url('/')}#correct-{STAMP}")
        await page.get_by_label("Room").fill("9")
        await page.get_by_role("button", name="Ask AI to sort it out").click()
        await page.get_by_text("Filled in below as a draft").wait_for()
        await page.get_by_text("It listened to the recording.").wait_for()
        assert rig.fake.lent
        address = page.locator("[name=address]")
        room = page.locator("[name=room]")
        business = page.locator("[name=business]")
        delta = page.get_by_label("Delta", exact=True)
        assert await address.input_value() == "12 Smith Road"
        assert await delta.is_checked()
        assert await page.get_by_label("Transcript", exact=True).input_value() == said
        # What was typed or saved by hand stays, and is only offered.
        assert await room.input_value() == "9"
        assert await business.input_value() == "Oak Lodge"
        await page.get_by_role("button", name="Use: Room").click()
        assert await room.input_value() == "4"
        await page.get_by_role("button", name="Put back: Severity").click()
        assert not await delta.is_checked()
        await page.get_by_role("button", name="Use: Severity").click()
        assert await delta.is_checked()
        assert await page.evaluate("document.body.scrollWidth <= innerWidth")
        if SHOTS:
            await page.evaluate("scrollTo(0, 0)")
            await page.screenshot(path=f"{SHOTS}/sort-{scheme}.png", full_page=True)
        before = store.get(STAMP)
        assert before is not None
        assert before.transcript == heard
        await page.get_by_role("button", name="Save", exact=True).click()
        await page.locator("#home").wait_for()
        call = store.get(STAMP)
        assert call is not None
        assert (call.transcript, call.severity, call.age, call.nature, call.room) == (
            said,
            "Delta",
            "80",
            "Falls",
            "4",
        )
        assert call.corrected["transcript"] == heard
        assert call.business == "Oak Lodge"
        assert not rig.fake.pushes
        await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_ask_about_all(rig: Rig, scheme: str) -> None:  # noqa: PLR0915
    """One tap fills in every waiting page as a draft; each is saved by hand."""
    store = rig.pipeline.store
    for i in range(3):
        store.save(
            Call(
                f"ask{i}",
                f"2026-01-0{4 - i}T10:00:00",
                "test",
                status="done",
                kind="medical",
                nature="Falls",
                transcript="EMS call. Smite Road for an 80 year old, Delta response.",
                severity="Delta",
            )
        )
    good = {
        "transcript": "EMS call. 12 Smith Road for an 80 year old, Delta response.",
        "kind": "medical",
        "card": "Falls",
        "severity": "Delta",
        "age": "80",
        "address": "12 Smith Road",
        "guesses": "The road could also be Smythe Road.",
    }
    rig.fake.details = good
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page(
            viewport={"width": 390, "height": 844},
            color_scheme=scheme,
            device_scale_factor=2,
        )
        page.set_default_timeout(4000)
        await page.route(
            "https://tile.openstreetmap.org/**", lambda route: route.abort()
        )
        asked: list[str] = []
        hold, broken = asyncio.Event(), {"ask2"}

        async def sort_out(route: Any) -> None:
            key = route.request.url.split("/")[-2]
            asked.append(key)
            if key == "ask1":
                await hold.wait()
            if key in broken:
                await route.fulfill(status=400, json={"error": "The AI is busy."})
            else:
                await route.continue_()

        await page.route("**/sort_out", sort_out)
        await page.goto(str(rig.client.make_url("/")))
        banner = page.locator("#help")
        button = banner.get_by_role("button", name="Ask AI")
        start = banner.get_by_role("button", name="Start")
        beside = await button.bounding_box(), await start.bounding_box()
        assert beside[0] and beside[1] and beside[0]["y"] == beside[1]["y"]
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/ask-{scheme}.png")
        await button.click()
        await banner.get_by_text("looked at 2 of 3").wait_for()
        assert await button.is_disabled()

        # The first page is filled in, and nothing is saved.
        await start.click()
        address = page.locator("[name=address]")
        filled = page.get_by_text("Filled in below as a draft")
        await filled.wait_for()
        assert await address.input_value() == "12 Smith Road"
        await page.get_by_text("Smythe Road").wait_for()
        assert all(not call.address and not call.corrected for call in store.all())
        # It is still there after a reload, and what was typed since wins.
        await page.locator("[name=room]").fill("9")
        await address.fill("14 Smith Road")
        hold.set()
        await page.wait_for_function("!asking")
        await page.reload()
        await page.get_by_text("Smythe Road").wait_for()
        assert await address.input_value() == "14 Smith Road"
        await page.get_by_role("button", name="Use: Address").click()
        assert await address.input_value() == "12 Smith Road"
        await page.get_by_role("button", name=re.compile("^Save")).click()

        # The next one has its answer too, without asking again.
        await page.get_by_text("Call 2 of 3").wait_for()
        await filled.wait_for()
        assert sorted(asked) == ["ask0", "ask1", "ask2"]
        await page.reload()
        await page.get_by_role("button", name="Discard it").click()
        await filled.wait_for(state="hidden")
        assert await address.input_value() == ""
        await page.get_by_role("button", name="Calls").click()

        # What failed or was discarded can be asked about again.
        await button.click()
        await banner.get_by_text("1 of 2 didn't work. The AI is busy.").wait_for()
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/asked-{scheme}.png")
        broken.clear()
        await button.click()
        await banner.get_by_text("The AI looked at all of them").wait_for()
        assert await button.count() == 0
        assert await page.evaluate("document.body.scrollWidth <= innerWidth")
        if SHOTS:
            await page.screenshot(path=f"{SHOTS}/done-{scheme}.png")
        first = store.get("ask0")
        assert first is not None
        assert (first.address, first.room) == ("12 Smith Rd", "9")
        assert not rig.fake.pushes
        await browser.close()
