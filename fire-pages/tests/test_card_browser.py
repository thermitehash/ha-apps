"""Browser smoke test of the dashboard card, light and dark."""

from __future__ import annotations

import dataclasses
from dataclasses import replace
from datetime import datetime, timedelta
import os
from typing import Any

import pytest

from fire_pages.card import CARD_FILE
from fire_pages.pipeline import maps_url
from fire_pages.store import Call

from .conftest import Rig

playwright = pytest.importorskip("playwright.async_api")
SHOTS = os.environ.get("FIRE_PAGES_SCREENSHOTS")

# Just enough of Home Assistant's dashboard for a card to run in.
PAGE = """<!doctype html><html><head><meta name="viewport"
  content="width=device-width"><style>
:root { color-scheme: light dark;
  --primary-text-color: light-dark(#141414, #e1e1e1);
  --secondary-text-color: light-dark(#5e5e5e, #9b9b9b);
  --secondary-background-color: light-dark(#e5e5e5, #282828);
  --divider-color: light-dark(#ddd, #333); --primary-color: #0288d1; }
body { margin: 0; padding: 12px; font: 14px/1.45 system-ui;
  background: light-dark(#fafafa, #111); }
fire-pages-card { box-sizing: border-box; border: 1px solid var(--divider-color); }
ha-card { display: block; border-radius: 12px; border: 1px solid var(--divider-color);
  background: light-dark(#fff, #1c1c1c); }
</style></head><body></body></html>"""

TILE = """<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256">
<path fill="#f2efe9" d="M0 0h256v256H0z"/><path stroke="#fff" stroke-width="10"
d="M0 90h256M80 0v256M200 90v166"/></svg>"""

SETUP = """(config) => {
  window.calls = [];
  window.refuse = false;
  window.hass = (state) => ({
    config: { latitude: 40, longitude: -89 },
    states: { "binary_sensor.fire_pages_recent_call": { state } },
    callWS: async (message) => {
      window.calls.push(message);
      if (window.refuse) throw { code: "unauthorized" };
      return message.type.endsWith("info") ? { ingress_url: "/" } : { session: "abc" };
    },
  });
  window.show = (config) => {
    document.querySelector("fire-pages-card")?.remove();
    const card = document.createElement("fire-pages-card");
    card.setConfig({ type: "custom:fire-pages-card", ...config });
    card.hass = window.hass("on");
    document.body.append(card);
  };
  window.show(config);
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", [(390, 844), (1280, 800)])
async def test_card(  # noqa: PLR0915 - one walk through the card's states
    rig: Rig, scheme: str, size: tuple[int, int]
) -> None:
    store = rig.pipeline.store
    started = datetime.now() - timedelta(minutes=12)
    call = Call(
        "a",
        started.isoformat(timespec="seconds"),
        "test",
        status="done",
        kind="medical",
        nature="Breathing Problems",
        severity="Delta",
        age="83",
        business="Example Care Home",
        address="123 Example Street",
        address_sure=True,
        cross_streets="Oak Street",
        details="Conscious, on oxygen.",
        latitude=40.03,
        longitude=-89.02,
        maps_url=maps_url("123 Example Street", "Springfield, IL"),
    )
    store.save(call)
    errors: list[str] = []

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
        page.on("pageerror", lambda error: errors.append(str(error)))

        async def tile(route: Any) -> None:
            await route.fulfill(content_type="image/svg+xml", body=TILE)

        async def blank(route: Any) -> None:
            await route.fulfill(content_type="text/html", body=PAGE)

        async def shoot(name: str) -> None:
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{size[0]}-{scheme}.png")

        async def seconds() -> int:
            minutes, rest = (await card.locator(".timer").inner_text()).split(":")
            return int(minutes) * 60 + int(rest)

        async def show(config: str) -> None:
            await page.evaluate(f"window.show({config})")

        await page.route("https://tile.openstreetmap.org/**", tile)
        await page.route("**/dashboard", blank)
        await page.goto(str(rig.client.make_url("/dashboard")))
        code = CARD_FILE.read_text(encoding="utf-8").replace("__SLUG__", "abc_pages")
        # Loading it twice, as a stale resource would, must do no harm.
        await page.add_script_tag(content=code)
        await page.add_script_tag(content=code)
        assert await page.evaluate("window.customCards.length") == 1
        form = await page.evaluate(
            "customElements.get('fire-pages-card').getConfigForm().schema"
        )
        assert [f["name"] for f in form] == [
            "show_map",
            "map_auto",
            "map_zoom",
            "show_timer",
            "show_earlier",
            "hide_patient",
            "full_height",
        ]
        assert form[1]["visible"]["field"] == "show_map"
        assert len(form[2]["visible"]["conditions"]) == 2

        await page.evaluate(SETUP, {})
        card = page.locator("fire-pages-card")
        await card.get_by_role("heading", name="83 yo, Breathing Problems").wait_for()
        assert {m["slug"] for m in await page.evaluate("window.calls")} == {"abc_pages"}
        assert 12 * 60 <= await seconds() < 13 * 60
        assert await card.locator(".band.now.delta").count() == 1
        assert await card.locator(".map img").count() > 1
        place = card.locator(".place")
        assert "google.com/maps" in str(await place.get_attribute("href"))
        assert (await place.inner_text()).startswith("Example Care Home\n123 Example")
        await page.wait_for_timeout(300)
        await shoot("card")

        # The pin stays in the middle at every zoom; odd values are put right.
        for zoom, used in ((12, 12), (17, 17), (99, 18), ("'x'", 15)):
            await show(f"{{ map_zoom: {zoom} }}")
            tile_url = f'.map img[src^="https://tile.openstreetmap.org/{used}/"]'
            await card.locator(tile_url).first.wait_for()
        await show("{}")
        await card.locator(".timer").wait_for()

        # A second page of the same call adds a line and leaves the timer running.
        again = started + timedelta(minutes=9)
        store.save(
            Call(
                "b",
                again.isoformat(timespec="seconds"),
                "test",
                status="done",
                kind="medical",
                repeat_of="a",
                details="Now unresponsive.",
            )
        )
        before = await seconds()
        await page.evaluate(
            "document.querySelector('fire-pages-card').hass = window.hass('changed')"
        )
        await card.get_by_text("2nd page, ").wait_for()
        await card.get_by_text("Now unresponsive.").wait_for()
        assert before <= await seconds() < before + 20
        width = "document.documentElement.scrollWidth <= innerWidth"
        assert await page.evaluate(width)
        await shoot("card-repeat")

        await show("{ show_map: false, show_timer: false, hide_patient: true }")
        await card.get_by_text("12 minutes ago").wait_for()
        await card.get_by_role("heading", name="Medical call").wait_for()
        assert await card.locator(".map, .timer").count() == 0
        text = await card.inner_text()
        assert "83" not in text and "unresponsive" not in text
        await shoot("card-plain")

        # Without a level the card says so, and has no color of its own.
        store.save(dataclasses.replace(call, severity="No EMD"))
        await show("{}")
        await card.get_by_text("No EMD", exact=True).wait_for()
        assert await card.locator(".band.now.none").count() == 1
        await shoot("card-no-emd")
        store.save(call)

        # An old call loses its color and its timer.
        for key in ("a", "b"):
            old = store.get(key)
            assert old is not None
            old.paged_at = (
                datetime.fromisoformat(old.paged_at) - timedelta(days=3)
            ).isoformat()
            store.save(old)
        await show("{}")
        await card.get_by_text("3 days ago").wait_for()
        await card.get_by_text("Last call · ").wait_for()
        assert await card.locator(".now, .timer").count() == 0
        await shoot("card-old")
        await browser.close()

        browser = await p.chromium.launch(
            executable_path=os.environ.get("FIRE_PAGES_CHROMIUM")
        )
        page = await browser.new_page()
        page.set_default_timeout(8000)
        await page.route("**/dashboard", blank)
        await page.goto(str(rig.client.make_url("/dashboard")))
        await page.add_script_tag(content=code)
        await page.evaluate(SETUP.replace("refuse = false", "refuse = true"), {})
        refused = "Sign in to Home Assistant to see fire calls."
        await page.locator("fire-pages-card").get_by_text(refused).wait_for()
        await browser.close()
    assert errors == []


PAST = (datetime.now() - timedelta(days=9)).isoformat()
MARKS = """(card) => {
  const map = card.shadowRoot.querySelector(".map").getBoundingClientRect();
  return ["i", "svg"].map((mark) => {
    const box = card.shadowRoot.querySelector(`.map ${mark}`).getBoundingClientRect();
    return box.left >= map.left && box.right <= map.right
      && box.top >= map.top && box.bottom <= map.bottom;
  });
}"""
FITS = """(card) => {
  const words = card.shadowRoot.querySelector(".words");
  const map = card.shadowRoot.querySelector(".map");
  return document.documentElement.scrollHeight <= innerHeight
    && words.scrollHeight <= words.clientHeight + 1
    && (!map || map.clientHeight > 150);
}"""


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", [(390, 844), (960, 540), (1280, 740)])
async def test_wall_screen_and_auto_zoom(  # noqa: PLR0915 - one walk through it
    rig: Rig, scheme: str, size: tuple[int, int]
) -> None:
    store = rig.pipeline.store
    call = Call(
        "a",
        (datetime.now() - timedelta(minutes=4)).isoformat(timespec="seconds"),
        "test",
        status="done",
        kind="medical",
        nature="Breathing Problems",
        severity="Delta",
        age="83",
        business="Example Care Home",
        address="123 Example Street",
        address_sure=True,
        cross_streets="Oak Street and Elm Street",
        details="Conscious, on oxygen.",
        latitude=40.03,
        longitude=-89.02,
        maps_url=maps_url("123 Example Street", "Springfield, IL"),
    )
    errors: list[str] = []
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
        page.on("pageerror", lambda error: errors.append(str(error)))

        async def tile(route: Any) -> None:
            await route.fulfill(content_type="image/svg+xml", body=TILE)

        async def blank(route: Any) -> None:
            # A view of type Panel gives its one card the whole screen.
            body = PAGE.replace("padding: 12px;", "height: 100vh;")
            await route.fulfill(content_type="text/html", body=body)

        async def shoot(name: str) -> None:
            if SHOTS:
                await page.screenshot(path=f"{SHOTS}/{name}-{size[0]}-{scheme}.png")

        await page.route("https://tile.openstreetmap.org/**", tile)
        await page.route("**/dashboard", blank)
        await page.goto(str(rig.client.make_url("/dashboard")))
        await page.add_script_tag(
            content=CARD_FILE.read_text(encoding="utf-8").replace("__SLUG__", "abc")
        )
        wall = {"full_height": True, "map_auto": True}
        await page.evaluate(SETUP, wall)
        card = page.locator("fire-pages-card")
        await card.get_by_text("No calls yet.").wait_for()
        await shoot("wall-empty")

        store.save(call)
        await page.evaluate("(config) => window.show(config)", wall)
        await card.get_by_role("heading", name="83 yo, Breathing Problems").wait_for()
        await page.wait_for_timeout(300)
        await shoot("wall")
        assert await card.evaluate(MARKS) == [True, True]
        assert await card.evaluate(FITS)
        assert await card.locator("a").count() == 0

        # Long details get smaller text instead of a scroll bar.
        call.details = "Caller says the patient is short of breath and pale. " * 8
        store.save(call)
        await page.evaluate("(config) => window.show(config)", wall)
        await card.get_by_text("short of breath").wait_for()
        await page.wait_for_timeout(300)
        assert await card.evaluate(FITS)
        await shoot("wall-long")

        # Earlier calls here get only the space that is left.
        assert await card.locator(".earlier").count() == 0
        for i in range(5):
            store.save(
                replace(
                    call,
                    key=f"old{i}",
                    paged_at=(datetime.now() - timedelta(days=9 + i * 20)).isoformat(),
                    nature="Falls",
                    severity="Alpha",
                    details="",
                )
            )
        for details, name in (("Conscious.", "wall-earlier"), (call.details, "")):
            store.save(replace(call, details=details, room="29"))
            store.save(replace(call, key="old0", room="29", details="", paged_at=PAST))
            await page.evaluate("(config) => window.show(config)", wall)
            await card.get_by_text("Possible repeat patient").wait_for()
            await page.wait_for_timeout(300)
            assert await card.evaluate(FITS)
            if name:
                listed = await card.locator(".earlier p:visible").count()
                assert listed > 0 or size[1] < 600
                await shoot(name)
        await page.evaluate("window.show({ show_earlier: false })")
        await card.get_by_text("123 Example Street, Room 29").wait_for()
        assert await card.locator(".earlier").count() == 0
        await page.evaluate("window.show({ show_map: false })")
        await card.get_by_text("Recent calls here").wait_for()
        assert await card.locator(".earlier p").count() == 3
        await shoot("card-earlier")

        # Auto zoom goes out for a distant call, on an ordinary card too.
        call.latitude, call.longitude, call.details = 40.9, -88.2, "Mutual aid."
        store.save(call)
        await page.evaluate("window.show({ map_auto: true })")
        await card.get_by_text("Mutual aid.").wait_for()
        await page.wait_for_timeout(300)
        assert await card.evaluate(MARKS) == [True, True]
        assert await card.locator("a.map").count() == 1

        # Without a place on the map the words take the whole screen.
        call.latitude = call.longitude = None
        store.save(call)
        await page.evaluate("(config) => window.show(config)", wall)
        await card.locator(".full.plain h2").wait_for()
        await card.get_by_text("Unknown location").wait_for()
        assert await card.evaluate(FITS)
        await browser.close()
    assert errors == []
