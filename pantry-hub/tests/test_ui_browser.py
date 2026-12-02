"""Browser smoke tests of the v0.4.0 UI (Playwright + Chromium).

Skipped when Playwright isn't installed (the regular test jobs); the "UI smoke"
CI job installs it (``pip install -e ".[dev,ui]"``) and uploads the
screenshots. Locally: set PANTRY_HUB_SCREENSHOTS=<dir> to keep them.

The page is served through :class:`IngressProxy`, under
``/api/hassio_ingress/<token>/`` like Home Assistant does, so every URL the
page builds is checked against a non-root prefix.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
import os
from pathlib import Path
import time
from typing import Any

from aiochainway.testing import FakeUR4, ScriptedTag
import pytest

from pantry_hub.store import Link
from pantry_hub.web import WebUI

from .conftest import free_port
from .fake_grocy import Entry, FakeGrocy
from .fake_ha import FakeHomeAssistant
from .ingress_proxy import IngressProxy
from .test_door_reading import DOOR, DoorRig

pw = pytest.importorskip("playwright.async_api")

PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c63f8cfc0f01f0005000201a5f6e3c50000000049454e44ae426082"
)
UNLINKED = "E28011700000020F1A2B5D19"
SIZES = {"phone": (390, 844), "wide": (1280, 800)}


def shots_dir(tmp_path: Path) -> Path:
    d = Path(os.environ.get("PANTRY_HUB_SCREENSHOTS") or tmp_path / "shots")
    d.mkdir(parents=True, exist_ok=True)
    return d


class Stack:
    """Hub + web UI + ingress proxy + browser."""

    def __init__(self, rig: DoorRig) -> None:
        self.rig = rig
        self.ui: WebUI | None = None
        self.proxy: IngressProxy | None = None
        self.pw: Any = None
        self.browser: Any = None
        self.errors: list[str] = []

    async def start(self) -> None:
        self.ui = WebUI(self.rig.h, allowed_peers=["*"])
        port = free_port()
        await self.ui.start("127.0.0.1", port)
        self.proxy = IngressProxy(f"http://127.0.0.1:{port}")
        await self.proxy.start()
        self.pw = await pw.async_playwright().start()
        self.browser = await self.pw.chromium.launch()

    async def stop(self) -> None:
        if self.browser is not None:
            await self.browser.close()
        if self.pw is not None:
            await self.pw.stop()
        if self.proxy is not None:
            await self.proxy.stop()
        if self.ui is not None:
            await self.ui.stop()

    async def page(
        self, size: str = "phone", scheme: str = "light", tab: str = "pantry"
    ) -> Any:
        w, h = SIZES[size]
        page = await self.browser.new_page(
            viewport={"width": w, "height": h}, color_scheme=scheme
        )
        page.on(
            "console",
            lambda m: (
                self.errors.append(f"console {m.type}: {m.text}")
                if m.type in ("error", "warning")
                else None
            ),
        )
        page.on("pageerror", lambda e: self.errors.append(f"pageerror: {e}"))
        assert self.proxy is not None
        prefix = self.proxy.prefix
        page.on(
            "request",
            lambda r: (
                self.errors.append(f"request outside ingress: {r.url}")
                if prefix not in r.url
                else None
            ),
        )
        await page.goto(self.proxy.url + f"#/{tab}")
        await page.wait_for_selector("#app:not([aria-busy])", timeout=5000)
        return page


async def no_horizontal_scroll(page: Any) -> None:
    width = await page.evaluate(
        "() => [document.documentElement.scrollWidth, window.innerWidth]"
    )
    assert width[0] <= width[1], f"horizontal scroll: {width}"


@pytest.fixture
async def stack(
    tmp_path: Path, grocy: FakeGrocy, ha: FakeHomeAssistant, fake: FakeUR4
) -> AsyncIterator[Stack]:
    ha.add_entity(DOOR, "off", friendly_name="Pantry door", device_class="door")
    ha.add_entity(
        "binary_sensor.back_door", "on", friendly_name="Back door", device_class="door"
    )
    ha.add_entity(
        "binary_sensor.hall_motion",
        "off",
        friendly_name="Hall motion",
        device_class="motion",
    )
    beans = grocy.add_product("Black beans", ["0001"])
    beans.picture = PNG
    oats = grocy.add_product("Rolled oats", ["0002"])
    tomatoes = grocy.add_product("Diced tomatoes", ["0003"])
    epcs = {
        f"E2801170000002{i:010X}": p
        for i, p in enumerate([beans, beans, oats, tomatoes, tomatoes, tomatoes])
    }
    fake.scenario = [ScriptedTag(e) for e in epcs] + [ScriptedTag(UNLINKED)]
    rig = DoorRig(tmp_path, grocy, ha, fake)
    await rig.start(closed_sweep_interval_s=60.0)
    assert rig.store is not None
    for epc, product in epcs.items():
        await rig.store.create_link(
            Link(epc, product.id, product.name, 1.0), location_id=1
        )
    await rig.sweeps(1, timeout=10)
    await rig.settled()
    s = Stack(rig)
    await s.start()
    yield s
    await s.stop()
    await s.rig.stop()  # a test may have swapped in another hub


@pytest.fixture
async def empty_stack(
    tmp_path: Path, grocy: FakeGrocy, ha: FakeHomeAssistant, fake: FakeUR4
) -> AsyncIterator[Stack]:
    """Zero tags, reader offline, no door sensor: what Heather sees today."""
    rig = DoorRig(tmp_path, grocy, ha, fake)
    await rig.start(door_entity="", closed_sweep_interval_s=60.0)
    await fake.stop()
    s = Stack(rig)
    await s.start()
    yield s
    await s.stop()
    await s.rig.stop()  # a test may have swapped in another hub


# Smoke render --------------------------------------------------------------------


@pytest.mark.parametrize("size", ["phone", "wide"])
async def test_smoke_render_every_tab(stack: Stack, size: str, tmp_path: Path) -> None:
    out = shots_dir(tmp_path)
    for scheme in ("light", "dark"):
        page = await stack.page(size, scheme)
        assert await page.text_content("#title") == "Pantry"
        await page.wait_for_selector("text=All good")
        await page.wait_for_selector("text=Black beans")
        assert await page.text_content(".qty >> nth=0") == "2"
        await page.wait_for_selector("text=1 tag isn’t linked to a product")
        await no_horizontal_scroll(page)
        await page.screenshot(
            path=str(out / f"{size}-{scheme}-pantry.png"), full_page=True
        )
        await page.click("nav.tabs >> text=Tags")
        await page.wait_for_selector("text=Not linked yet · 1")
        await page.wait_for_selector("text=Linked · 6")
        await no_horizontal_scroll(page)
        await page.screenshot(
            path=str(out / f"{size}-{scheme}-tags.png"), full_page=True
        )
        await page.click("nav.tabs >> text=Settings")
        await page.wait_for_selector("text=Door: CLOSED")
        await page.wait_for_selector("text=Back door")  # the picker list
        await no_horizontal_scroll(page)
        await page.screenshot(
            path=str(out / f"{size}-{scheme}-settings.png"), full_page=True
        )
        footer = await page.text_content(".foot")
        assert footer is not None and stack.rig.h.version in footer
        assert stack.rig.h.version not in (await page.text_content("#title") or "")
        await page.close()
    assert stack.errors == []


async def test_empty_offline_no_door(empty_stack: Stack, tmp_path: Path) -> None:
    out = shots_dir(tmp_path)
    for size in SIZES:
        page = await empty_stack.page(size)
        await page.wait_for_selector("text=Reader offline")
        await page.wait_for_selector("text=Nothing detected yet")
        await page.wait_for_selector("text=No door sensor")
        await no_horizontal_scroll(page)
        await page.screenshot(
            path=str(out / f"{size}-empty-pantry.png"), full_page=True
        )
        # Details hold the diagnostics.
        await page.click("button.health")
        await page.wait_for_selector("#health-details >> text=Reader online")
        assert await page.get_attribute("button.health", "aria-expanded") == "true"
        await page.click("nav.tabs >> text=Settings")
        await page.wait_for_selector("text=NO SENSOR")
        assert await page.is_disabled("button[data-action=check-start]")
        await page.screenshot(
            path=str(out / f"{size}-empty-settings.png"), full_page=True
        )
        await page.close()
    assert empty_stack.errors == []


# Freshness -----------------------------------------------------------------------


async def test_fresh_data_without_reload(stack: Stack) -> None:
    t0 = time.monotonic()
    page = await stack.page()
    await page.wait_for_selector("text=Black beans")
    assert time.monotonic() - t0 < 3.0  # within 1 s of load in practice
    assert (await page.text_content("#fresh") or "").startswith("Updated")
    # A change on the server shows up by itself (3 s poll), no reload.
    assert stack.rig.store is not None
    await stack.rig.store.add_needs_product("4242", "kitchen", time.time())
    await page.wait_for_selector("text=1 barcode needs a Grocy product", timeout=6000)


async def test_refetch_on_visibility_pageshow_and_focus(stack: Stack) -> None:
    """How the side-menu stale page is fixed: these events refetch at once."""
    page = await stack.page()
    count = "() => window.__pantryHub.poller.count"

    async def after(js: str) -> int:
        before = await page.evaluate(count)
        await page.wait_for_timeout(300)  # past the 250 ms coalescing window
        await page.evaluate(js)
        await page.wait_for_timeout(150)
        return int(await page.evaluate(count)) - int(before)

    visible = """() => {
      Object.defineProperty(document, 'hidden', {value: false, configurable: true});
      document.dispatchEvent(new Event('visibilitychange'));
    }"""
    assert await after(visible) == 1
    assert (
        await after(
            "() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: true}))"
        )
        == 1
    )
    assert (
        await after(
            "() => window.dispatchEvent(new PageTransitionEvent('pageshow', {persisted: false}))"
        )
        == 0
    )
    assert await after("() => window.dispatchEvent(new Event('focus'))") == 1
    # Hidden: no immediate fetch, and the next one waits 30 s instead of 3 s.
    hidden = """() => {
      Object.defineProperty(document, 'hidden', {value: true, configurable: true});
      document.dispatchEvent(new Event('visibilitychange'));
    }"""
    assert await after(hidden) == 0
    before = await page.evaluate(count)
    await page.wait_for_timeout(4000)
    assert await page.evaluate(count) == before
    assert await after(visible) == 1


async def test_offline_banner_after_three_failures(stack: Stack) -> None:
    page = await stack.page()
    await page.evaluate("() => { window.__pantryHub.poller.visibleMs = 200; }")
    assert stack.ui is not None
    await stack.ui.stop()  # Pantry Hub goes away
    await page.wait_for_selector("text=Can’t reach Pantry Hub — retrying", timeout=8000)
    assert await page.get_attribute("#offline", "role") == "alert"
    stack.errors[:] = [e for e in stack.errors if "Failed to load resource" not in e]


# Actions -------------------------------------------------------------------------


async def test_actions_go_through_fetch(stack: Stack) -> None:
    page = await stack.page(tab="tags")
    reloads: list[str] = []
    page.on("framenavigated", lambda f: reloads.append(f.url))
    # How to link → steps + the manual link form; link the unlinked tag.
    await page.click("button[data-action=toggle-howto]")
    await page.wait_for_selector("text=Double-click the linking station’s button")
    await page.fill(f"form[data-epc='{UNLINKED}'] input[name=target]", "0002")
    await page.click(f"form[data-epc='{UNLINKED}'] button[type=submit]")
    await page.wait_for_selector(f"#toast >> text=Linked {UNLINKED} to Rolled oats")
    await page.wait_for_selector("text=Not linked yet · 0")
    await page.wait_for_selector("text=Linked · 7")
    # Search, then the ⋯ menu → Unlink (with a confirm dialog).
    await page.fill("#tag-search", "rolled")
    await page.wait_for_function(
        "() => document.querySelectorAll('#s-linked li.item').length === 2"
    )
    page.once("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await page.click("#s-linked li.item >> nth=0 >> button[data-action=toggle-menu]")
    await page.click("#s-linked button[data-action=confirm-unlink]")
    await page.wait_for_selector("#toast >> text=Unlinked")
    await page.wait_for_selector("text=Linked · 6")
    # Check now on the Pantry screen.
    await page.click("nav.tabs >> text=Pantry")
    await page.click("text=Check now")
    await page.wait_for_selector("#toast >> text=Checking the pantry now")
    assert all("#/" in url for url in reloads), reloads  # hash changes only
    assert stack.errors == []


# Settings: picker and door check -----------------------------------------------


async def test_picker_search_and_select(stack: Stack) -> None:
    await stack.rig.stop()
    rig = DoorRig(stack.rig.tmp, stack.rig.grocy, stack.rig.ha, stack.rig.fake)
    await rig.start(door_entity="", closed_sweep_interval_s=60.0)
    stack.rig = rig
    assert stack.ui is not None
    stack.ui.hub = rig.h
    page = await stack.page(tab="settings")
    await page.wait_for_selector("text=No sensor chosen yet")
    await page.fill("#picker-search", "back")
    await page.wait_for_function(
        "() => document.querySelectorAll('#s-picker .option').length === 1"
    )
    await page.click("#s-picker .option")
    await page.wait_for_selector("#toast >> text=Door sensor: binary_sensor.back_door")
    await page.wait_for_selector("text=Door: OPEN")  # Back door is "on"
    assert rig.h.door_entity_source == "web_ui"
    assert stack.errors == []


async def test_door_check_looks_right(stack: Stack) -> None:
    page = await stack.page(tab="settings")
    await page.wait_for_selector("text=Door: CLOSED")
    await page.click("button[data-action=check-start]")
    await page.wait_for_selector("text=Open the pantry door now…")
    await stack.rig.ha.set_state(DOOR, "on")
    await page.wait_for_selector("text=Looks right ✓", timeout=8000)
    assert stack.rig.h.door_inverted is False


async def test_door_check_offers_flip_for_reversed_sensor(stack: Stack) -> None:
    # A reversed sensor: the door is shut but it says "on".
    await stack.rig.ha.set_state(DOOR, "on")
    page = await stack.page(tab="settings")
    await page.wait_for_selector("text=Door: OPEN")
    await page.click("button[data-action=check-start]")
    await page.wait_for_selector("text=Open the pantry door now…")
    await stack.rig.ha.set_state(DOOR, "off")  # opened: it says "off"
    await page.wait_for_selector(
        "text=This sensor reports the opposite. Flip it?", timeout=8000
    )
    await page.click("button[data-action=check-flip]")
    await page.wait_for_selector("text=Flipped ✓")
    await page.wait_for_selector("text=Door: OPEN")
    assert stack.rig.h.door_inverted is True
    assert stack.rig.store is not None
    assert await stack.rig.store.get_meta("door_inverted") == "1"
    # The Advanced switch shows it and turns it back.
    await page.click("summary >> text=Advanced")
    assert await page.is_checked("#inverted")
    await page.click("#inverted")
    await page.wait_for_selector("#toast >> text=Open/closed as reported")
    await page.wait_for_selector("text=Door: CLOSED")
    assert await stack.rig.store.get_meta("door_inverted") == "0"
    assert stack.errors == []


# v0.4.1: pictures + Just bought -----------------------------------------------


async def test_pictures_and_just_bought(
    stack: Stack, ha: FakeHomeAssistant, tmp_path: Path
) -> None:
    hub = stack.rig.h
    now = hub.wall()

    from datetime import UTC, datetime

    from .fake_kroger import FakeKroger, item

    def at(age_s: float) -> str:
        return datetime.fromtimestamp(now - age_s, UTC).isoformat()

    kroger = FakeKroger(ha)  # Kroger Restock v0.17.2 shapes
    kroger.recent = [
        item(item_id="1", barcode="0001", name="Black beans", received_at=at(3600)),
        item(
            item_id="2",
            barcode="0099",
            name="Old crackers",
            quantity=1,
            received_at=at(20 * 86400),
        ),
    ]
    assert hub.ha_api is not None and hub.just_bought is not None
    assert hub.pictures is not None
    await hub.ha_api.services(refresh=True)
    await hub.pictures.refresh_available()
    assert await hub.just_bought.catch_up() == 2
    out = shots_dir(tmp_path)
    for scheme in ("light", "dark"):
        page = await stack.page("phone", scheme)
        await page.wait_for_selector("text=Just bought · 3 items to tag")
        await page.wait_for_selector("text=×3 of 3 to tag")
        await page.wait_for_selector("summary:has-text('Older · 1')")
        # Thumbnails: the picture loads for Black beans, an icon otherwise.
        await page.wait_for_function(
            "() => [...document.querySelectorAll('#s-items img.pic')]"
            ".some(i => i.complete && i.naturalWidth > 0)"
        )
        assert await page.locator("#s-items .pic.ph").count() >= 1
        await no_horizontal_scroll(page)
        await page.screenshot(
            path=str(out / f"phone-{scheme}-just-bought.png"), full_page=True
        )
        await page.close()
    page = await stack.page("phone")
    await page.click("#s-bought button:has-text('Not tagging')")
    box = page.locator("form[data-form='skip'] input[name='add_stock']")
    assert await box.is_checked()  # default: add to Grocy stock
    await page.click("form[data-form='skip'] button:has-text('Cancel')")
    await page.click("#s-bought button:has-text('Tag them') >> nth=0")
    await page.wait_for_selector("text=Tap each Black beans on the station")
    await page.wait_for_selector("text=0 of 3 linked")
    await page.click("nav.tabs >> text=Tags")
    await page.wait_for_function(
        "() => [...document.querySelectorAll('#s-linked img.pic')]"
        ".some(i => i.complete && i.naturalWidth > 0)"
    )
    await page.click("nav.tabs >> text=Settings")
    await page.wait_for_selector("button:has-text('Fetch missing pictures')")
    await page.screenshot(
        path=str(out / "phone-light-settings-pictures.png"), full_page=True
    )
    await page.close()
    assert stack.errors == []


# v0.4.3: sidebar freshness, Unload, camera scanner, stock-take ----------------


async def test_sidebar_panel_shows_latest_state(stack: Stack) -> None:
    """Opening Pantry Hub from the HA sidebar: current data, no pull-to-refresh.

    Home Assistant shows an app in an iframe that it removes when you switch
    to another panel and creates again when you come back; the companion app
    also hides / shows the page when it goes to the background.
    """
    assert stack.proxy is not None and stack.rig.store is not None
    page = await stack.browser.new_page(viewport={"width": 390, "height": 844})
    page.on("pageerror", lambda e: stack.errors.append(f"pageerror: {e}"))
    url = stack.proxy.url
    await page.set_content(
        f'<div id="panel"><iframe id="app" src="{url}" style="width:390px;height:800px"></iframe></div>'
    )
    frame = page.frame_locator("#app")
    await frame.locator("text=Black beans").wait_for(timeout=5000)
    # Something changes while the panel is closed…
    await page.evaluate("() => document.getElementById('app').remove()")
    await stack.rig.store.add_needs_product("4242", "kitchen", time.time())
    # …and the panel is opened again: the latest state at once (well inside
    # the 3 s poll), with no reload or pull-to-refresh.
    t0 = time.monotonic()
    await page.evaluate(
        f"""() => {{
          const f = document.createElement('iframe');
          f.id = 'app'; f.src = {url!r}; f.style = 'width:390px;height:800px';
          document.getElementById('panel').append(f);
        }}"""
    )
    await frame.locator("text=1 barcode needs a Grocy product").wait_for(timeout=2500)
    assert time.monotonic() - t0 < 2.5
    # The companion app goes to the background and comes back: the page
    # refreshes when it becomes visible (polling slowed down so only the
    # visibility event can explain the update).
    app = page.frame(url=lambda u: stack.proxy is not None and stack.proxy.prefix in u)
    assert app is not None
    await app.evaluate("() => { window.__pantryHub.poller.visibleMs = 600000; }")
    await app.wait_for_timeout(400)
    await stack.rig.store.add_needs_product("4343", "kitchen", time.time())
    await app.wait_for_timeout(400)
    assert await frame.locator("text=2 barcodes need a Grocy product").count() == 0
    await app.evaluate(
        """() => {
          Object.defineProperty(document, 'hidden', {value: false, configurable: true});
          document.dispatchEvent(new Event('visibilitychange'));
        }"""
    )
    await frame.locator("text=2 barcodes need a Grocy product").wait_for(timeout=1500)
    # Back/forward (bfcache or not): still the latest state.
    await page.goto(url)
    await page.wait_for_selector("text=2 barcodes need a Grocy product")
    await page.goto("about:blank")
    await stack.rig.store.add_needs_product("4444", "kitchen", time.time())
    await page.go_back()
    await page.wait_for_selector("text=3 barcodes need a Grocy product", timeout=2500)
    await page.close()
    assert stack.errors == []


def _session(hub: Any) -> Any:
    """The hub's scan session (a function, so mypy doesn't keep its narrowing)."""
    return hub.scans.session


async def test_unload_with_phone_scanner(stack: Stack, tmp_path: Path) -> None:
    hub = stack.rig.h
    assert hub.scans is not None
    page = await stack.page("phone")
    await page.wait_for_selector("#s-bought >> text=Just bought")
    zxing_requests: list[str] = []
    page.on(
        "request", lambda r: zxing_requests.append(r.url) if "zxing" in r.url else None
    )
    await page.click("#s-bought button:has-text('Start unloading')")
    await page.wait_for_selector("text=Unloading")
    assert hub.scans.session is not None and hub.scans.session.mode == "unload"
    await page.click("#s-bought button:has-text('Scan barcode')")
    await page.wait_for_selector(".scanner[role='dialog']")
    # Headless Chromium has no BarcodeDetector and no camera: the bundled
    # ZXing loads from the app (never a CDN) and typing works.
    await page.wait_for_function("() => !!window.ZXing", timeout=5000)
    assert zxing_requests and all(
        stack.proxy is not None and stack.proxy.prefix in u for u in zxing_requests
    )
    await page.fill(".scanner input[name='code']", "0001")
    await page.click(".scanner button:has-text('Add')")
    await page.wait_for_selector(".scanner-status >> text=Just bought: Black beans ×1")
    await page.fill(".scanner input[name='code']", "0001")
    await page.click(".scanner button:has-text('Add')")
    await page.wait_for_selector(".scanner-status >> text=Just bought: Black beans ×2")
    await page.screenshot(path=str(shots_dir(tmp_path) / "phone-unload-scanner.png"))
    await page.click(".scanner button:has-text('Done')")
    await page.wait_for_selector("#s-bought >> text=×2 of 2 to tag")
    await no_horizontal_scroll(page)
    await page.screenshot(
        path=str(shots_dir(tmp_path) / "phone-unload.png"), full_page=True
    )
    await page.click("#s-bought button:has-text('Stop unloading')")
    await page.wait_for_selector("#s-bought button:has-text('Start unloading')")
    assert not await page.locator("text=Stop unloading").count()
    assert (await stack.rig.h.scans.state())["phase"] == ""  # type: ignore[union-attr]
    assert _session(hub) is None
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []


async def test_stocktake_flow_in_browser(stack: Stack, tmp_path: Path) -> None:
    from .fake_grocy import Entry

    hub = stack.rig.h
    grocy = stack.rig.grocy
    rice = grocy.add_product("Basmati rice", ["7001"])
    grocy.entries.append(Entry("seedrice", rice.id, 1.0, 1, "seeded", None))
    assert hub.grocy_untagged is not None
    await hub.grocy_untagged.refresh()
    page = await stack.page("phone", tab="tags")
    # Grocy-only stock is offered for tagging, not duplicated.
    await page.wait_for_selector("#s-grocy-untagged >> text=Basmati rice")
    await page.wait_for_selector("#s-grocy-untagged >> text=1 in Grocy")
    page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await page.click("#s-stocktake button:has-text('Start stock-take')")
    await page.wait_for_selector("#s-stocktake >> text=Counting")
    await page.click("#s-stocktake button:has-text('Scan barcode')")
    for _ in range(2):
        await page.fill(".scanner input[name='code']", "7001")
        await page.click(".scanner button:has-text('Add')")
        await page.wait_for_timeout(300)
    await page.wait_for_selector(".scanner-status >> text=Basmati rice — 2 counted")
    await page.click(".scanner button:has-text('Done')")
    # Typed quantity.
    field = page.locator("#s-stocktake form[data-form='count'] input[name='counted']")
    await field.fill("3")
    await page.click("#s-stocktake form[data-form='count'] button:has-text('Save')")
    await page.wait_for_selector("text=Counted 3")
    await page.click("#s-stocktake button:has-text('Finish stock-take')")
    await page.wait_for_selector("table.review >> text=Basmati rice")
    row = page.locator("table.review tr", has_text="Basmati rice")
    assert "+2" in (await row.text_content() or "")
    await no_horizontal_scroll(page)
    await page.screenshot(
        path=str(shots_dir(tmp_path) / "phone-stocktake-review.png"), full_page=True
    )
    await page.click("form[data-form='apply'] button:has-text('Apply to Grocy')")
    await page.wait_for_selector("#s-stocktake >> text=Applied")
    assert grocy.amount(rice.id) == 3
    await page.wait_for_selector("#s-stocktake button:has-text('Tag 3')")
    await page.click("#s-stocktake button:has-text('Close stock-take')")
    await page.wait_for_selector("#s-stocktake button:has-text('Start stock-take')")
    await page.close()
    assert stack.errors == []


async def test_no_tags_product_in_browser(
    stack: Stack, grocy: FakeGrocy, tmp_path: Path
) -> None:
    """0.4.6: set a product to No tags, − / + / Used up with Undo, Use mode."""
    hub = stack.rig.h
    salt = grocy.add_product("Sea salt", ["0009"])
    grocy.entries.append(Entry("salt1", salt.id, 2, 1, "seed", None))
    await hub.set_tracking(salt.id, "none")
    page = await stack.page("phone")
    row = page.locator("#s-items li", has_text="Sea salt")
    await row.wait_for()
    assert await row.locator(".mode-label", has_text="No tags").count() == 1
    await row.locator("button[aria-label='Add one Sea salt']").click()
    await page.wait_for_selector("#toast >> text=Added 1 × Sea salt")
    await page.wait_for_function(
        "() => document.querySelector(\"#s-items li .qty[aria-label='3 in the pantry']\")"
    )
    assert grocy.amount(salt.id) == 3
    await page.click("#toast button:has-text('Undo')")
    await page.wait_for_selector("#toast >> text=Undone: Added 1 × Sea salt")
    assert grocy.amount(salt.id) == 2
    await row.locator("button:has-text('Used up')").click()
    await page.wait_for_selector("#toast >> text=Sea salt used up (2)")
    assert grocy.amount(salt.id) == 0
    # Used up: hidden under All, shown under the No tags filter.
    await page.wait_for_function(
        "() => ![...document.querySelectorAll('#s-items li')].some((li) => li.textContent.includes('Sea salt'))"
    )
    await page.click("#s-items .chip:has-text('No tags')")
    await row.wait_for()
    assert not await page.locator("#s-items li", has_text="Black beans").count()
    await row.locator("button[aria-label='Add one Sea salt']").click()
    await page.wait_for_selector("#toast >> text=Added 1 × Sea salt")
    await page.click("#s-items .chip:has-text('Tagged')")
    await page.wait_for_selector("#s-items >> text=Black beans")
    assert not await page.locator("#s-items li", has_text="Sea salt").count()
    await page.click("#s-items .chip:has-text('All')")
    await row.wait_for()
    # Use mode: phone scanner, typed barcode.
    await page.click("#s-items button:has-text('Use items')")
    await page.wait_for_selector(".scanner[role='dialog'] >> text=Use: scan each")
    await page.fill(".scanner input[name='code']", "0009")
    await page.click(".scanner button:has-text('Add')")
    await page.wait_for_selector(".scanner-status >> text=Used 1 × Sea salt (No tags)")
    assert grocy.amount(salt.id) == 0
    await page.screenshot(path=str(shots_dir(tmp_path) / "phone-use-scanner.png"))
    await page.click(".scanner button:has-text('Done')")
    await no_horizontal_scroll(page)
    await page.screenshot(
        path=str(shots_dir(tmp_path) / "phone-no-tags.png"), full_page=True
    )
    # Settings: counts and "Use RFID tags".
    await page.goto(stack.proxy.url + "#/settings")  # type: ignore[union-attr]
    await page.wait_for_selector("#s-tracking >> text=1 product with No tags")
    page.once("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await page.click("#s-tracking button:has-text('Use RFID tags')")
    await page.wait_for_selector("#s-tracking >> text=0 products with No tags")
    assert not hub.is_no_tags(salt.id)
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_scanner_buttons_page(stack: Stack, scheme: str, tmp_path: Path) -> None:
    """0.4.7: Settings → Scanner buttons at 390 px, light and dark."""
    from pantry_hub import buttons

    hub = stack.rig.h
    sent: list[tuple[str, str, dict[str, Any]]] = []

    async def command(station: str, kind: str, body: dict[str, Any]) -> None:
        sent.append((station, kind, body))

    hub._buttons_command = command  # type: ignore[method-assign]
    settings = {**buttons.DEFAULTS, "short_hold_s": 2.0, "long_hold_s": 5.0}
    hub.station_buttons["kroger_scanner"] = {
        **settings,
        "rfid": False,
        "version": "0.5.0",
    }
    hub.mark_dirty()
    page = await stack.page("phone", scheme=scheme, tab="settings")
    card = page.locator("#s-buttons")
    await card.locator("select[data-gesture='double']").wait_for()
    assert await card.locator("select").count() == 6
    assert await card.locator("text=Needs the RFID reader — not detected").count() == 1
    # A dropdown saves at once; the description follows.
    await card.locator("select[data-gesture='double']").select_option("sync")
    await page.wait_for_selector("#toast >> text=Double press: Sync Kroger cart now")
    assert sent[-1] == ("kroger_scanner", "set", {"double": "sync"})
    await card.locator("text=Retries anything queued").wait_for()
    # Try it.
    await card.locator("button[data-gesture='single']").click()
    await page.wait_for_selector("#toast >> text=Sent to the scanner: Status check")
    assert sent[-1] == ("kroger_scanner", "run", {"gesture": "single"})
    # Hold times.
    await card.locator("input[name='short_hold_s']").fill("3")
    await card.locator("input[name='long_hold_s']").fill("3.5")
    await card.locator("button:has-text('Save hold times')").click()
    await page.wait_for_selector("#toast >> text=at least 1 s longer")
    # Reset with confirm.
    page.once("dialog", lambda d: asyncio.ensure_future(d.accept()))
    await card.locator("button:has-text('Reset to defaults')").click()
    await page.wait_for_selector("#toast >> text=Buttons reset to defaults")
    assert sent[-1][1:] == ("set", {"reset": True})  # type: ignore[comparison-overlap]
    await no_horizontal_scroll(page)
    await card.scroll_into_view_if_needed()
    await card.screenshot(
        path=str(shots_dir(tmp_path) / f"phone-scanner-buttons-{scheme}.png")
    )
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []


# 0.4.8 ---------------------------------------------------------------------------


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_new_barcode_prompt_pops_on_scan(
    stack: Stack, grocy: FakeGrocy, scheme: str, tmp_path: Path
) -> None:
    """0.4.8: an unknown barcode asks what it is at once, above the camera."""
    hub = stack.rig.h
    assert hub.scans is not None
    page = await stack.page("phone", scheme=scheme)
    await page.click("#s-bought button:has-text('Start unloading')")
    await page.click("#s-bought button:has-text('Scan barcode')")
    await page.wait_for_function("() => !!window.ZXing", timeout=5000)
    await page.fill(".scanner input[name='code']", "011110639271")
    await page.click(".scanner button:has-text('Add')")
    prompt = page.locator("#name-prompt")
    await prompt.wait_for()
    assert await prompt.locator("text=1 scan while unloading").count() == 1
    assert (
        await page.evaluate(
            "() => document.activeElement && document.activeElement.name"
        )
        == "name"
    )
    await no_horizontal_scroll(page)
    await page.screenshot(
        path=str(shots_dir(tmp_path) / f"phone-new-barcode-{scheme}.png")
    )
    await prompt.locator("input[name='name']").fill("Pepper jack")
    await prompt.locator("label.choice:has-text('Fridge')").click()
    await prompt.locator("button:has-text('Add to Grocy')").click()
    await page.wait_for_selector("#toast >> text=Created Pepper jack")
    assert not await page.locator("#name-prompt").count()
    created = next(p for p in grocy.products.values() if p.name == "Pepper jack")
    assert created.location_id == 2
    # The scan that waited is booked: a Just bought row of 1.
    await page.click(".scanner button:has-text('Done')")
    await page.wait_for_selector("#s-bought >> text=Pepper jack")
    # "Later" keeps it on the Tags page without asking again.
    await page.evaluate("() => window.__pantryHub.ui.prompted.clear()")
    await hub.scans.scan("0099887766", "unload")
    await prompt.wait_for()
    await prompt.locator("button:has-text('Later')").click()
    await page.click("nav.tabs >> text=Tags")
    await page.wait_for_selector("#s-needs >> text=1 to add once named")
    await page.wait_for_timeout(3500)  # a poll later: still not asked again
    assert not await page.locator("#name-prompt").count()
    await page.click("#s-needs button:has-text('Name it')")
    await prompt.wait_for()
    await page.keyboard.press("Escape")
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_fridge_and_freezer_setting(
    stack: Stack, grocy: FakeGrocy, scheme: str, tmp_path: Path
) -> None:
    """0.4.8: Settings → Fridge and freezer at 390 px, light and dark."""
    grocy.locations[3] = "Chest freezer"
    assert stack.rig.h.cold is not None
    await stack.rig.h.cold.refresh(force=True)
    page = await stack.page("phone", scheme=scheme, tab="settings")
    card = page.locator("#s-cold")
    sw = card.locator("input[data-change='cold']")
    await sw.wait_for()
    assert not await sw.is_checked()
    await sw.click()
    await page.wait_for_selector("#toast >> text=won't be tagged")
    await card.locator("text=kept cold so far").wait_for()
    await card.locator("input[value='3']").uncheck()
    await page.wait_for_selector("#toast >> text=Fridge and freezer: Fridge")
    await card.locator("button:has-text('Pick automatically')").wait_for()
    await no_horizontal_scroll(page)
    await card.scroll_into_view_if_needed()
    await card.screenshot(
        path=str(shots_dir(tmp_path) / f"phone-fridge-freezer-{scheme}.png")
    )
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_best_by_while_unloading(
    stack: Stack, scheme: str, tmp_path: Path
) -> None:
    """0.4.8: an optional best-by date for each unloaded item (camera and card)."""
    hub = stack.rig.h
    assert hub.scans is not None and hub.best_by is not None
    page = await stack.page("phone", scheme=scheme)
    await page.click("#s-bought button:has-text('Start unloading')")
    await page.click("#s-bought button:has-text('Scan barcode')")
    await page.wait_for_function("() => !!window.ZXing", timeout=5000)
    await page.fill(".scanner input[name='code']", "0001")
    await page.click(".scanner button:has-text('Add')")
    extra = page.locator(".scanner-extra .best-by")
    await extra.locator("text=Best by (optional)").wait_for()
    await extra.locator("button:has-text('2 weeks')").click()
    await extra.locator("button[aria-pressed='true']:has-text('2 weeks')").wait_for()
    await extra.locator(".label >> text=Best by ").wait_for()
    (pid,) = list(hub.best_by.state())
    await no_horizontal_scroll(page)
    await page.screenshot(
        path=str(shots_dir(tmp_path) / f"phone-best-by-scanner-{scheme}.png")
    )
    await page.click(".scanner button:has-text('Done')")
    card = page.locator("#s-bought .unloading")
    await card.locator(".best-by button[aria-pressed='true']").wait_for()
    # A typed date works too and replaces the chip.
    await card.locator("input[data-change='best-by']").fill("2030-05-04")
    await card.locator("input[data-change='best-by']").dispatch_event("change")
    await page.wait_for_selector("#toast >> text=best by May 4")
    assert hub.best_by.state() == {pid: "2030-05-04"}
    await page.evaluate("() => document.activeElement && document.activeElement.blur()")
    await card.locator(".best-by .label >> text=Best by May 4").wait_for()
    await page.wait_for_selector("#toast", state="hidden", timeout=6000)
    await no_horizontal_scroll(page)
    await card.screenshot(path=str(shots_dir(tmp_path) / f"phone-best-by-{scheme}.png"))
    await card.locator("button:has-text('Clear')").click()
    await page.wait_for_selector("#toast >> text=best-by date cleared")
    assert hub.best_by.state() == {}
    await page.click("#s-bought button:has-text('Stop unloading')")
    await page.close()
    stack.errors[:] = [e for e in stack.errors if "NotFoundError" not in e]
    assert stack.errors == []
