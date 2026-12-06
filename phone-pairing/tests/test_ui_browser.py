"""Browser smoke test: 390x844 and 1280x800, light and dark, save flow.

Skipped without Playwright. Set PHONE_PAIRING_SCREENSHOTS to a folder to keep
screenshots.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from .conftest import Rig

playwright_api = pytest.importorskip("playwright.async_api")

SHOTS = os.environ.get("PHONE_PAIRING_SCREENSHOTS")
if SHOTS:
    Path(SHOTS).mkdir(parents=True, exist_ok=True)


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("size", [(390, 844), (1280, 800)])
async def test_page(rig: Rig, scheme: str, size: tuple[int, int]) -> None:
    url = str(rig.client.make_url("/"))
    async with playwright_api.async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(
                viewport={"width": size[0], "height": size[1]}, color_scheme=scheme
            )
            errors: list[str] = []
            page.on(
                "console",
                lambda m: errors.append(m.text) if m.type == "error" else None,
            )
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(url)
            card = page.locator('[data-device="dev_new"]')
            await card.wait_for()
            assert "Paired" in await card.inner_text()
            assert (
                "Carried by: Heather Smith"
                in await page.locator('[data-device="dev_named"]').inner_text()
            )
            width = await page.evaluate("document.documentElement.scrollWidth")
            assert width <= size[0], "horizontal scroll"
            if SHOTS:
                await page.screenshot(
                    path=f"{SHOTS}/phone-pairing-{size[0]}-{scheme}.png", full_page=True
                )
            await card.locator("input").fill("Grandma's iPhone")
            await card.locator("select").select_option("jenna")
            await card.locator("button.primary").click()
            named = page.locator('[data-device="dev_new"]')
            await page.get_by_text("Carried by: Jenna Smith").wait_for()
            assert "Grandma's iPhone" in await named.inner_text()
            assert "Nothing waiting" in await page.locator("#new").inner_text()
            assert errors == []
        finally:
            await browser.close()
    dev = next(d for d in rig.fake.data["devices"] if d["id"] == "dev_new")
    assert dev["name_by_user"] == "Grandma's iPhone"


async def test_two_phones_warning_and_validation(rig: Rig) -> None:
    rig.fake.data["persons"][1]["device_trackers"] = [
        "device_tracker.private_ble_device_fabf11"
    ]
    rig.fake.data["persons"][1]["device_trackers"].append(
        "device_tracker.private_ble_device_0a1b2c"
    )
    url = str(rig.client.make_url("/"))
    async with playwright_api.async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            await page.goto(url)
            warn = page.locator(".warn")
            await warn.wait_for()
            assert "Jenna Smith is linked to" in await warn.inner_text()
            if SHOTS:
                await page.screenshot(
                    path=f"{SHOTS}/phone-pairing-390-two-phones.png", full_page=True
                )
            card = page.locator('[data-device="dev_new"]')
            await card.locator("button.primary").click()
            await card.get_by_text("Give the device a name.").wait_for()
        finally:
            await browser.close()


async def test_station_controls(rig: Rig) -> None:
    url = str(rig.client.make_url("/"))
    async with playwright_api.async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            await page.goto(url)
            card = page.locator('[data-station="dev_station"]')
            await card.wait_for()
            assert "Phones see it as WoodbinePair" in await card.inner_text()
            await card.get_by_role("button", name="Stop advertising").click()
            await card.get_by_text("Not advertising").wait_for()
            await card.locator("input").fill("Bad!")
            await card.get_by_role("button", name="Rename").click()
            await card.get_by_text("1 to 12").wait_for()
            await card.locator("input").fill("Woodbine 2")
            await card.get_by_role("button", name="Rename").click()
            await card.get_by_role("button", name="Start advertising").click()
            await card.get_by_text("Phones see it as Woodbine 2").wait_for()
        finally:
            await browser.close()
