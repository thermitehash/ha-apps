"""Car beacons (iBeacon devices) for the fake Home Assistant."""

from __future__ import annotations

from typing import Any

SERENITY = "device_tracker.serenity_ibeacon"
LUNA = "device_tracker.luna_ibeacon"
GENERIC = "fda50693-a4e2-4fb1-afcf-c6eb07647825"
TESLA = "74278bda-b644-4520-8f0c-720eaf059935"


def add_beacons(data: dict[str, Any]) -> None:
    """Serenity and Luna (car beacons), a Tesla's own signal, a neighbour's
    beacon, and a Tesla that drove past weeks ago (hidden).
    """
    for device_id, name, tracker, state, uuid, changed in (
        ("dev_serenity", "Serenity", SERENITY, "home", GENERIC, None),
        ("dev_luna", "Luna", LUNA, "not_home", GENERIC, None),
        (
            "dev_tesla",
            "S7c56cf3c403ff624C 90D4",
            "device_tracker.s7c56_90d4",
            "home",
            TESLA,
            "2026-12-08T06:00:00+00:00",
        ),
        ("dev_gs", "GS-81B0AE", "device_tracker.gs_81b0ae", "home", GENERIC, None),
        (
            "dev_gone",
            "Sa05f209165cb0edeC AB2E",
            "device_tracker.sa05_ab2e",
            "unavailable",
            TESLA,
            "2026-11-20T06:00:00+00:00",
        ),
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
            {
                "entity_id": tracker,
                "platform": "ibeacon",
                "device_id": device_id,
                "unique_id": f"{uuid}_1_2_AA:BB:CC:DD:EE:{len(name):02d}",
            }
        )
        data["states"].append(
            {"entity_id": tracker, "state": state, "last_changed": changed}
        )
