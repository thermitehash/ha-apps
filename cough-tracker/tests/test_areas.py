"""Putting each room's Cough Tracker device in the room's Home Assistant area."""

from __future__ import annotations

from typing import Any

from cough_tracker.__main__ import _place_devices
from cough_tracker.config import parse_room
from cough_tracker.ha import HomeAssistant


class FakeHA(HomeAssistant):
    """Device registry over a fake websocket."""

    def __init__(self, devices: list[dict[str, Any]], appear_after: int = 0) -> None:
        super().__init__("token", "http://core")
        self.devices = devices
        self.calls = 0
        self.appear_after = appear_after
        self.updates: list[dict[str, Any]] = []

    async def ws(self, message: dict[str, Any]) -> Any:
        if message["type"] == "config/device_registry/list":
            self.calls += 1
            return self.devices if self.calls > self.appear_after else []
        self.updates.append(message)
        return {}


def _room(area: str) -> Any:
    raw = {"name": "Adeline", "camera_entity": "camera.c", "gate": "switch.s=on"}
    return parse_room({**raw, "area": area} if area else raw, 0.25)


DEVICE = {
    "id": "dev1",
    "identifiers": [["mqtt", "cough_tracker_adeline"]],
    "area_id": None,
}


async def test_device_moved_to_the_area_once() -> None:
    ha = FakeHA([dict(DEVICE)])
    await _place_devices(ha, (_room("adeline_s_room"),), wait_s=0)
    assert ha.updates == [
        {
            "type": "config/device_registry/update",
            "device_id": "dev1",
            "area_id": "adeline_s_room",
        }
    ]
    already = FakeHA([{**DEVICE, "area_id": "adeline_s_room"}])
    await _place_devices(already, (_room("adeline_s_room"),), wait_s=0)
    assert already.updates == []


async def test_waits_for_discovery_and_skips_rooms_without_area() -> None:
    ha = FakeHA([dict(DEVICE)], appear_after=2)
    await _place_devices(ha, (_room("adeline_s_room"),), wait_s=0)
    assert len(ha.updates) == 1
    none = FakeHA([dict(DEVICE)])
    await _place_devices(none, (_room(""),), wait_s=0)
    assert none.calls == 0 and none.updates == []
    missing = FakeHA([])
    await _place_devices(missing, (_room("x"),), tries=3, wait_s=0)
    assert missing.calls == 3 and missing.updates == []
