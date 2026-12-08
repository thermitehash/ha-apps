"""Car beacons (iBeacon devices) for the fake Home Assistant."""

from __future__ import annotations

from typing import Any

SERENITY = "device_tracker.serenity_ibeacon"
LUNA = "device_tracker.luna_ibeacon"


def add_beacons(data: dict[str, Any]) -> None:
    """Serenity and Luna (car beacons) plus a stranger's beacon."""
    for device_id, name, tracker, state in (
        ("dev_serenity", "Serenity", SERENITY, "home"),
        ("dev_luna", "Luna", LUNA, "not_home"),
        ("dev_gs", "GS-81B0AE", "device_tracker.gs_81b0ae", "home"),
    ):
        data["devices"].append(
            {
                "id": device_id,
                "name": name,
                "name_by_user": None,
                "config_entries": ["entry_ibeacon"],
                "created_at": 1790000000.0,
            }
        )
        data["entities"].append(
            {"entity_id": tracker, "platform": "ibeacon", "device_id": device_id}
        )
        data["states"].append({"entity_id": tracker, "state": state})
