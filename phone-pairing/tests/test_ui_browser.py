"""Browser smoke test: 390x844 and 1280x800, light and dark, save flow.

Skipped without Playwright. Set PHONE_PAIRING_SCREENSHOTS to a folder to keep
screenshots.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import os
from pathlib import Path

import pytest

from phone_pairing import service

from .beacons import add_beacons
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
            heather = page.locator('[data-owner="heather"]')
            assert "Heather Smith" in await heather.locator(".group-name").inner_text()
            assert await heather.locator('[data-device="dev_named"]').count() == 1
            width = await page.evaluate("document.documentElement.scrollWidth")
            assert width <= size[0], "horizontal scroll"
            if SHOTS:
                await page.screenshot(
                    path=f"{SHOTS}/phone-pairing-{size[0]}-{scheme}.png", full_page=True
                )
            # Kind, then owner, then a colour for someone without one.
            await card.locator("button.primary").click()
            await card.get_by_text("Choose a kind.").wait_for()
            await card.locator("input").fill("Grandma's iPhone")  # guesses Phone
            await card.locator("button.primary").click()
            await card.get_by_text("Choose an owner, or Nobody.").wait_for()
            await card.locator("#p-dev_new-person").select_option("guest")
            await card.locator("button.primary").click()
            await card.get_by_text("Pick a colour for Guest.").wait_for()
            if SHOTS and size[0] == 390:
                await card.screenshot(
                    path=f"{SHOTS}/phone-pairing-390-new-{scheme}.png"
                )
            await card.locator("#p-dev_new-person").select_option("jenna")
            assert await card.locator(".color-pick .swatch").count() == 0
            await card.locator("button.primary").click()
            named = page.locator('[data-device="dev_new"]')
            await page.locator(
                '[data-owner="jenna"] [data-device="dev_new"]'
            ).wait_for()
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
            # Already linked to Jenna, so only the kind is missing.
            await card.locator("button.primary").click()
            await card.get_by_text("Choose a kind.").wait_for()
            await card.locator("select").first.select_option("phone")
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
            assert "Watch (guessed)" in text
            assert "rooms only" in text
            assert (
                await page.locator(
                    '[data-owner="heather"] [data-device="dev_watch"]'
                ).count()
                == 1
            )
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
            await page.locator(
                '[data-owner="jenna"] [data-device="dev_new"]'
            ).wait_for()
            await watch.get_by_role("button", name="Edit").click()
            await watch.locator("select").first.select_option("watch")
            await watch.locator("button.primary").click()
            await watch.get_by_text("Watch · rooms only").wait_for()
            text = await watch.inner_text()
            assert "(guessed)" not in text
            assert "rooms only" in text
            phone = await page.locator('[data-device="dev_named"]').inner_text()
            assert "sets home/away" in phone
            assert errors == []
        finally:
            await browser.close()
    labels = {d["id"]: d.get("labels") for d in rig.fake.data["devices"]}
    assert labels["dev_new"] == ["watch", "owner_jenna_smith"]
    assert labels["dev_watch"] == ["watch", "owner_heather_smith"]


def _household(rig: Rig) -> None:
    """Heather: phone, work phone, watch; Jenna: phone; Nobody: an iPad."""
    extra = [
        ("dev_work", "a1", "Heather's Work iPhone", "heather"),
        ("dev_hwatch", "a2", "Heather's Apple Watch", "heather"),
        ("dev_jphone", "a3", "Jenna's iPhone", "jenna"),
        ("dev_ipad", "a4", "Eleanor's iPad", None),
    ]
    rig.fake.data["labels"] += [
        {
            "label_id": "own_h",
            "name": "Owner: Heather",
            "description": "[phone-pairing owner heather]",
        },
        {
            "label_id": "own_j",
            "name": "Owner: Jenna",
            "description": "[phone-pairing owner jenna]",
        },
    ]
    now = datetime.now(UTC)
    for minutes, (dev, suffix, name, owner) in zip(
        (12, 95, 3, 600), extra, strict=True
    ):
        tracker = f"device_tracker.private_ble_device_{suffix}"
        rig.fake.data["devices"].append(
            {
                "id": dev,
                "name": f"Private BLE Device {suffix}",
                "name_by_user": name,
                "config_entries": [f"entry_{dev}"],
                "labels": {"heather": ["own_h"], "jenna": ["own_j"]}.get(
                    owner or "", []
                ),
            }
        )
        rig.fake.data["entities"] += [
            {
                "entity_id": tracker,
                "platform": "private_ble_device",
                "device_id": dev,
                "unique_id": f"irk{suffix}_device_tracker",
            },
            # Bermuda's Area sensor for the same device (same address).
            {
                "entity_id": f"sensor.{dev}_area",
                "platform": "bermuda",
                "device_id": f"bermuda_{dev}",
                "unique_id": f"irk{suffix}",
            },
        ]
        changed = (now - timedelta(minutes=minutes)).isoformat()
        rig.fake.data["states"] += [
            {"entity_id": tracker, "state": "home", "last_changed": changed},
            {
                "entity_id": f"sensor.{dev}_area",
                # The iPad is out of range: Bermuda reports no area.
                "state": "unknown" if dev == "dev_ipad" else "Master Bedroom",
                "last_changed": changed,
            },
        ]
    rig.fake.data["persons"][1]["device_trackers"].append(
        "device_tracker.private_ble_device_a3"
    )


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_grouped_by_person(rig: Rig, scheme: str) -> None:
    _household(rig)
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
            await page.locator('[data-owner="heather"]').wait_for()
            owners = await page.locator("#named section.group").evaluate_all(
                "els => els.map(e => e.dataset.owner)"
            )
            assert owners == ["heather", "jenna", ""]
            heather = page.locator('[data-owner="heather"]')
            # Phone, work phone, watch: in that order, one chip each.
            devices = await heather.locator("[data-device]").evaluate_all(
                "els => els.map(e => e.dataset.device)"
            )
            assert devices == ["dev_named", "dev_work", "dev_hwatch"]
            # Icons take the person's colour (Heather's default is purple).
            style = await heather.locator(
                '[data-device="dev_work"] .icon'
            ).get_attribute("style")
            assert "#926bc7" in (style or "")
            nobody_style = await page.locator(
                '[data-device="dev_ipad"] .icon'
            ).get_attribute("style")
            assert not nobody_style
            # Moved 3 min ago = live (green, bold); 12 min = still live; 95 = not.
            live = await page.locator(".moved.live").evaluate_all(
                "els => els.map(e => e.closest('[data-device]').dataset.device)"
            )
            assert sorted(live) == ["dev_jphone", "dev_work"]
            shade = await heather.locator('[data-device="dev_work"]').get_attribute(
                "style"
            )
            assert "color-mix" in (shade or "")
            assert not await heather.locator(
                '[data-device="dev_hwatch"]'
            ).get_attribute("style")
            work = await heather.locator('[data-device="dev_work"]').inner_text()
            assert "moved 12m" in work
            ipad = await page.locator('[data-device="dev_ipad"]').inner_text()
            assert "not seen 10h" in ipad
            labels = await heather.locator(".chips .icon").evaluate_all(
                "els => els.map(e => e.getAttribute('aria-label'))"
            )
            assert labels == ["Phone", "Work phone", "Watch"]
            assert "HS" in await heather.locator(".avatar").inner_text()
            nobody = page.locator('[data-owner=""]')
            assert "Nobody" in await nobody.inner_text()
            assert await nobody.locator('[data-device="dev_ipad"]').count() == 1
            width = await page.evaluate("document.documentElement.scrollWidth")
            assert width <= 390, "horizontal scroll"
            if SHOTS:
                await page.locator("#named").screenshot(
                    path=f"{SHOTS}/phone-pairing-390-people-{scheme}.png"
                )
            # Tap the avatar to change the colour (Heather's default is purple).
            await heather.locator("button.avatar").click()
            await heather.locator('.swatch[data-color="teal"]').wait_for()
            if SHOTS:
                await page.locator("#named").screenshot(
                    path=f"{SHOTS}/phone-pairing-390-colour-{scheme}.png"
                )
            await heather.locator('.swatch[data-color="teal"]').click()
            await heather.locator(".swatch").first.wait_for(state="detached")
            style = await heather.locator("button.avatar").get_attribute("style")
            assert "#009688" in (style or "").lower() or "teal" in (style or "")
            assert errors == []
        finally:
            await browser.close()


@pytest.mark.parametrize("scheme", ["light", "dark"])
async def test_claim_car_beacon(rig: Rig, scheme: str) -> None:
    add_beacons(rig.fake.data)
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
            box = page.locator("details.beacons")
            await box.wait_for()
            assert "Other Bluetooth beacons (4)" in await box.inner_text()
            await box.locator("summary").click()
            beacon = page.locator('[data-beacon="dev_serenity"]')
            await beacon.get_by_role("button", name="It's a car").click()
            assert await beacon.locator("input").input_value() == "Serenity"
            assert await beacon.locator("select").first.input_value() == "car"
            await beacon.get_by_role("button", name="Save").click()
            await beacon.get_by_text("Choose the primary driver, or Nobody.").wait_for()
            await beacon.locator("select").nth(1).select_option("heather")
            await beacon.get_by_text("A car never marks anyone home").wait_for()
            if SHOTS:
                await box.screenshot(
                    path=f"{SHOTS}/phone-pairing-390-car-claim-{scheme}.png"
                )
            await beacon.get_by_role("button", name="Save").click()
            car = page.locator('[data-owner="heather"] [data-device="dev_serenity"]')
            await car.wait_for()
            assert "Car · never home/away" in await car.inner_text()
            assert "beacons (3)" in await page.locator("details.beacons").inner_text()
            tesla = page.locator('[data-beacon="dev_tesla"]')
            assert "Tesla (car's own Bluetooth)" in await tesla.inner_text()
            width = await page.evaluate("document.documentElement.scrollWidth")
            assert width <= 390, "horizontal scroll"
            if SHOTS:
                await page.locator("#named").screenshot(
                    path=f"{SHOTS}/phone-pairing-390-car-{scheme}.png"
                )
            assert errors == []
        finally:
            await browser.close()
    heather = next(p for p in rig.fake.data["persons"] if p["id"] == "heather")
    assert "device_tracker.serenity_ibeacon" not in heather["device_trackers"]
