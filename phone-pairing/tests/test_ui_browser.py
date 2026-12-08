"""Browser smoke test: 390x844 and 1280x800, light and dark, save flow.

Skipped without Playwright. Set PHONE_PAIRING_SCREENSHOTS to a folder to keep
screenshots.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from phone_pairing import service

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
            await card.locator("#p-dev_new-person").select_option("jenna")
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
            text = await warn.inner_text()
            assert "Jenna Smith is linked to 2 phones" in text
            assert "One phone and one watch per person is fine" in text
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


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_phone_and_watch(rig: Rig, scheme: str) -> None:
    """A watch linked next to the phone: no warning; kind follows the name."""
    rig.fake.data["devices"].append(
        {
            "id": "dev_watch",
            "name": "Private BLE Device 77aa77",
            "name_by_user": "Heather's Apple Watch",
            "config_entries": ["entry_watch"],
            "created_at": 1796600000.0,
        }
    )
    rig.fake.data["entities"].append(
        {
            "entity_id": "device_tracker.private_ble_device_77aa77",
            "platform": "private_ble_device",
            "device_id": "dev_watch",
        }
    )
    rig.fake.data["states"].append(
        {"entity_id": "device_tracker.private_ble_device_77aa77", "state": "home"}
    )
    rig.fake.data["persons"][0]["device_trackers"].append(
        "device_tracker.private_ble_device_77aa77"
    )
    # As on Woodbine after installing 0.3.0: the start-up migration has run.
    async with rig.page.ha.connect() as conn:
        await service.migrate(conn)
    url = str(rig.client.make_url("/"))
    async with playwright_api.async_playwright() as pw:
        browser = await pw.chromium.launch()
        try:
            page = await browser.new_page(
                viewport={"width": 390, "height": 844}, color_scheme=scheme
            )
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.goto(url)
            watch = page.locator('[data-device="dev_watch"]')
            await watch.wait_for()
            text = await watch.inner_text()
            assert "Watch (from its name)" in text
            assert "Worn by: Heather Smith" in text
            assert await page.locator(".warn").count() == 0
            # A new device named "…Watch" switches Kind to Watch by itself.
            card = page.locator('[data-device="dev_new"]')
            await card.locator("input").fill("Jenna's Apple Watch")
            assert await card.locator("select").first.input_value() == "watch"
            await card.locator("select").nth(1).select_option("jenna")
            await card.get_by_text("Owner only: room tracking").wait_for()
            if SHOTS:
                await page.screenshot(
                    path=f"{SHOTS}/phone-pairing-390-watch-{scheme}.png", full_page=True
                )
            width = await page.evaluate("document.documentElement.scrollWidth")
            assert width <= 390, "horizontal scroll"
            await card.locator("button.primary").click()
            await page.get_by_text("Worn by: Jenna Smith").wait_for()
            await watch.get_by_role("button", name="Edit").click()
            await watch.locator("select").first.select_option("watch")
            await watch.locator("button.primary").click()
            await watch.get_by_text("Worn by: Heather Smith").wait_for()
            text = await watch.inner_text()
            assert "(from its name)" not in text
            assert "Owner only (room tracking)" in text
            phone = await page.locator('[data-device="dev_named"]').inner_text()
            assert "Decides home/away" in phone
            assert errors == []
        finally:
            await browser.close()
    labels = {d["id"]: d.get("labels") for d in rig.fake.data["devices"]}
    assert labels["dev_new"] == ["watch", "owner_jenna_smith"]
    assert labels["dev_watch"] == ["watch", "owner_heather_smith"]
