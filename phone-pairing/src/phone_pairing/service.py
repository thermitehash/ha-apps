"""What the page shows and what Save/Remove do.

A "phone" is a device of the ``private_ble_device`` integration (one per
captured IRK; phones and iPads alike). It is *named* once ``name_by_user`` is
set. It is *linked* when its ``device_tracker`` entity is in a person's
``device_trackers``. Only the device a person always carries should be linked;
work phones and iPads stay unlinked so a device left at home never marks
someone home.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

DOMAIN = "private_ble_device"
MAX_NAME = 80


class Commands(Protocol):
    """What the service needs from a Home Assistant connection."""

    async def command(self, type_: str, **fields: Any) -> Any:
        """Send a websocket command and return its result."""

    async def delete_entry(self, entry_id: str) -> None:
        """Delete a config entry (REST only; no websocket command exists)."""


class PairingError(Exception):
    """A request the page sent can't be carried out (shown to the user)."""


@dataclass(frozen=True)
class Snapshot:
    """Everything read from Home Assistant for one page load or save."""

    devices: list[dict[str, Any]]
    entities: list[dict[str, Any]]
    persons: list[dict[str, Any]]
    states: dict[str, dict[str, Any]]


async def read(conn: Commands) -> Snapshot:
    """Read the registries, people and tracker states."""
    devices = await conn.command("config/device_registry/list")
    entities = await conn.command("config/entity_registry/list")
    persons = await conn.command("person/list")
    states = await conn.command("get_states")
    return Snapshot(
        devices=[d for d in devices or [] if isinstance(d, dict)],
        entities=[e for e in entities or [] if isinstance(e, dict)],
        persons=[
            p
            for p in (persons or {}).get("storage", [])
            if isinstance(p, dict) and p.get("id")
        ],
        states={
            s["entity_id"]: s
            for s in states or []
            if isinstance(s, dict) and isinstance(s.get("entity_id"), str)
        },
    )


def _trackers(snap: Snapshot) -> dict[str, str]:
    """``device_id -> device_tracker entity_id`` for Private BLE Device."""
    found: dict[str, str] = {}
    for ent in snap.entities:
        entity_id = ent.get("entity_id") or ""
        if (
            ent.get("platform") == DOMAIN
            and entity_id.startswith("device_tracker.")
            and ent.get("device_id")
        ):
            found[ent["device_id"]] = entity_id
    return found


def build_view(snap: Snapshot) -> dict[str, Any]:
    """Build the page model: new devices first, then named ones, plus people."""
    trackers = _trackers(snap)
    owner: dict[str, list[str]] = {}
    for person in snap.persons:
        for tracker in person.get("device_trackers") or []:
            owner.setdefault(tracker, []).append(person["id"])
    phones = []
    for device in snap.devices:
        device_id = device.get("id")
        if device_id not in trackers:
            continue
        tracker = trackers[device_id]
        state = snap.states.get(tracker, {}).get("state", "unknown")
        name_by_user = (device.get("name_by_user") or "").strip()
        phones.append(
            {
                "device_id": device_id,
                "tracker": tracker,
                "name": name_by_user or device.get("name") or tracker,
                "named": bool(name_by_user),
                "state": state,
                "person_ids": owner.get(tracker, []),
                "entry_id": next(iter(device.get("config_entries") or []), None),
                # When Private BLE Device created it = when it was paired at the
                # station; one phone pairs at a time, so this tells them apart.
                "paired_at": device.get("created_at"),
            }
        )
    # New devices newest first (the one just paired is on top); named by name.
    phones.sort(
        key=lambda p: (
            p["named"],
            p["name"].casefold() if p["named"] else -(p["paired_at"] or 0),
        )
    )
    tracker_set = set(trackers.values())
    people = []
    for person in sorted(snap.persons, key=lambda p: str(p.get("name", "")).casefold()):
        linked = [t for t in person.get("device_trackers") or [] if t in tracker_set]
        people.append(
            {"id": person["id"], "name": person.get("name", ""), "phones": linked}
        )
    return {"phones": phones, "people": people}


async def save(
    conn: Commands, device_id: str, name: str, person_id: str | None
) -> dict[str, Any]:
    """Rename the device and link it to ``person_id`` (None = nobody)."""
    name = " ".join(name.split())
    if not name:
        raise PairingError("Give the device a name.")
    if len(name) > MAX_NAME:
        raise PairingError(f"Keep the name under {MAX_NAME} characters.")
    snap = await read(conn)
    tracker = _trackers(snap).get(device_id)
    if tracker is None:
        raise PairingError("That device is no longer in Private BLE Device.")
    persons = {p["id"]: p for p in snap.persons}
    if person_id is not None and person_id not in persons:
        raise PairingError("That person no longer exists.")

    await conn.command(
        "config/device_registry/update", device_id=device_id, name_by_user=name
    )
    for pid, person in persons.items():
        current = list(person.get("device_trackers") or [])
        wanted = [t for t in current if t != tracker]
        if pid == person_id:
            wanted.append(tracker)
        if wanted != current:
            await conn.command("person/update", person_id=pid, device_trackers=wanted)
    return build_view(await read(conn))


async def remove(conn: Commands, device_id: str) -> dict[str, Any]:
    """Unlink the device from everyone and delete its Private BLE Device entry."""
    snap = await read(conn)
    tracker = _trackers(snap).get(device_id)
    device = next((d for d in snap.devices if d.get("id") == device_id), None)
    if tracker is None or device is None:
        raise PairingError("That device is no longer in Private BLE Device.")
    for person in snap.persons:
        current = list(person.get("device_trackers") or [])
        if tracker in current:
            await conn.command(
                "person/update",
                person_id=person["id"],
                device_trackers=[t for t in current if t != tracker],
            )
    for entry_id in device.get("config_entries") or []:
        await conn.delete_entry(entry_id)
    return build_view(await read(conn))
