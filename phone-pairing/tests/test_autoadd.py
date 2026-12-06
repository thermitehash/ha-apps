from __future__ import annotations

import asyncio
from typing import Any

from phone_pairing.autoadd import AutoAdd, Timing, handle_capture
from phone_pairing.ha import HomeAssistant

from .conftest import Rig
from .fake_ha import TOKEN

IRK = "fabf1193cd481ca9cd811a20bf3b5e6f"
FAST = Timing(settle=0, after_refresh=0, retry_every=0, attempts=3)
EVENT = {
    "irk": IRK,
    "mac": "00:11:22:33:44:55",
    "verification": "verified",
    "device_id": "dev_station",
}


async def no_sleep(_: float) -> None:
    return None


def services(rig: Rig) -> list[tuple[str, str, Any]]:
    return [
        (
            f["domain"],
            f["service"],
            f.get("target", {}).get("entity_id")
            or f.get("service_data", {}).get("notification_id"),
        )
        for k, f in rig.fake.calls
        if k == "call_service"
    ]


def ha(rig: Rig) -> HomeAssistant:
    return rig.page.ha


async def run(rig: Rig, data: dict[str, Any]) -> str:
    async with ha(rig).connect() as conn:
        return await handle_capture(conn, data, FAST, no_sleep)


async def test_verified_capture_rotates_station_and_adds(rig: Rig) -> None:
    assert await run(rig, EVENT) == "added"
    assert IRK in rig.fake.known_irks
    calls = services(rig)
    assert calls[:2] == [
        ("button", "press", "button.irk_capture_refresh_ble_identity"),
        ("text", "set_value", "text.irk_capture_ble_device_name"),
    ]
    set_name = next(
        f
        for k, f in rig.fake.calls
        if k == "call_service" and f["service"] == "set_value"
    )
    assert set_name["service_data"] == {"value": "WoodbinePair"}
    assert ("persistent_notification", "dismiss", "irk_capture_failed") in calls


async def test_irk_never_in_notifications(rig: Rig) -> None:
    rig.fake.not_found_before_heard = 99
    outcome = await run(rig, EVENT)
    assert outcome == "failed:irk_not_found"
    for k, f in rig.fake.calls:
        if k == "call_service":
            assert IRK not in str(f)
    notes = [
        f["service_data"]
        for k, f in rig.fake.calls
        if k == "call_service" and f["service"] == "create"
    ]
    assert "irk_not_found" in notes[-1]["message"]
    assert ("flow delete", {"flow_id": "flow1"}) in rig.fake.calls
    submits = [c for c in rig.fake.calls if c[0] == "flow submit"]
    assert len(submits) == FAST.attempts


async def test_retries_until_phone_heard(rig: Rig) -> None:
    rig.fake.not_found_before_heard = 2
    assert await run(rig, EVENT) == "added"
    assert len([c for c in rig.fake.calls if c[0] == "flow submit"]) == 3


async def test_already_tracked(rig: Rig) -> None:
    rig.fake.known_irks.add(IRK)
    assert await run(rig, EVENT) == "already"
    note = [
        f["service_data"]
        for k, f in rig.fake.calls
        if k == "call_service" and f["service"] == "create"
    ][-1]
    assert note["title"] == "Phone already tracked"


async def test_unverified_is_not_added(rig: Rig) -> None:
    assert await run(rig, {**EVENT, "verification": "mismatch"}) == "unverified"
    assert not any(c[0].startswith("flow") for c in rig.fake.calls)
    assert await run(rig, {**EVENT, "irk": "nothex"}) == "unverified"


async def test_station_without_entities_still_adds(rig: Rig) -> None:
    assert await run(rig, {**EVENT, "device_id": "dev_unknown"}) == "added"
    assert not any(s[0] in ("button", "text") for s in services(rig))


async def test_listener_end_to_end_and_reconnect(rig: Rig) -> None:
    auto = AutoAdd(ha(rig), timing=FAST, min_backoff=0.01, max_backoff=0.02)
    auto.start()
    try:
        await asyncio.wait_for(auto.connected.wait(), 5)
        for _ in range(50):
            if rig.fake.subscribers:
                break
            await asyncio.sleep(0.02)
        await rig.fake.fire("esphome.irk_captured", EVENT)
        for _ in range(100):
            if auto.results:
                break
            await asyncio.sleep(0.02)
        assert auto.results == ["added"]
        # Drop the subscription: the listener reconnects and resubscribes.
        for ws in rig.fake.subscribers:
            await ws.close()
        rig.fake.subscribers.clear()
        for _ in range(200):
            if rig.fake.subscribed >= 2:
                break
            await asyncio.sleep(0.02)
        assert rig.fake.subscribed >= 2
    finally:
        await auto.stop()


async def test_listener_survives_bad_token(rig: Rig) -> None:
    bad = HomeAssistant(ha(rig).url, "nope")
    auto = AutoAdd(bad, timing=FAST, min_backoff=0.01, max_backoff=0.02)
    auto.start()
    await asyncio.sleep(0.1)
    assert not auto.connected.is_set()
    await auto.stop()
    assert TOKEN != "nope"


async def test_turns_advertising_back_on_after_capture_limit(rig: Rig) -> None:
    for state in rig.fake.data["states"]:
        if state["entity_id"] == "switch.irk_capture_ble_advertising":
            state["state"] = "off"
    assert await run(rig, EVENT) == "added"
    assert ("switch", "turn_on", "switch.irk_capture_ble_advertising") in services(rig)


async def test_leaves_advertising_alone_when_on(rig: Rig) -> None:
    assert await run(rig, EVENT) == "added"
    assert not any(s[0] == "switch" for s in services(rig))
