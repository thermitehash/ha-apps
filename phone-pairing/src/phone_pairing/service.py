"""What the page shows and what Save/Remove do.

A "phone" is a device of the ``private_ble_device`` integration (one per
captured IRK; phones, watches and iPads alike). It is *named* once
``name_by_user`` is set. It is *linked* when its ``device_tracker`` entity is in
a person's ``device_trackers``.

Each device has a *kind*: phone, watch or tablet. The kind is stored as a
Home Assistant label on the device ("Phone", "Watch", "Tablet"), so
automations can read it too; a device without one is guessed from its name.
A person may be linked to one device of each kind (their phone *and* the
watch they wear); two of the same kind is what the warning is for. Work
phones and shared iPads stay unlinked so a device left at home never marks
someone home.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Protocol

DOMAIN = "private_ble_device"
MAX_NAME = 80
#: The IRK capture component keeps at most 12 of these characters.
STATION_NAME_RE = re.compile(r"^[A-Za-z0-9 _-]{1,12}$")
#: Device kinds, in the order the page offers them.
KINDS = ("phone", "watch", "tablet")
#: The label that marks each kind (matched by name, case ignored).
KIND_LABELS = {
    "phone": {"name": "Phone", "icon": "mdi:cellphone"},
    "watch": {"name": "Watch", "icon": "mdi:watch"},
    "tablet": {"name": "Tablet", "icon": "mdi:tablet"},
}
KIND_LABEL_DESCRIPTION = (
    "Device kind for Phone Pairing (Private BLE Device). One of each kind "
    "may be linked to a person."
)
_WATCH_RE = re.compile(r"\bwatch", re.IGNORECASE)
_TABLET_RE = re.compile(r"\b(ipad|tablet)", re.IGNORECASE)


def guess_kind(name: str) -> str:
    """Kind from a device name: "…Watch" -> watch, "…iPad" -> tablet."""
    if _WATCH_RE.search(name):
        return "watch"
    if _TABLET_RE.search(name):
        return "tablet"
    return "phone"


#: entity_id suffix -> role, for the pairing station's ESPHome entities.
STATION_ROLES = {
    ("button.", "refresh_ble_identity"): "refresh",
    ("text.", "ble_device_name"): "name",
    ("switch.", "ble_advertising"): "advertising",
    ("sensor.", "_status"): "status",
}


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
    labels: list[dict[str, Any]]

    def kind_label_ids(self) -> dict[str, str]:
        """``kind -> label_id`` for the kind labels that exist."""
        by_name = {
            str(lab.get("name") or "").casefold(): lab.get("label_id")
            for lab in self.labels
        }
        found = {}
        for kind, spec in KIND_LABELS.items():
            label_id = by_name.get(spec["name"].casefold())
            if label_id:
                found[kind] = str(label_id)
        return found


async def read(conn: Commands) -> Snapshot:
    """Read the registries, people and tracker states."""
    devices = await conn.command("config/device_registry/list")
    entities = await conn.command("config/entity_registry/list")
    persons = await conn.command("person/list")
    states = await conn.command("get_states")
    labels = await conn.command("config/label_registry/list")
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
        labels=[lab for lab in labels or [] if isinstance(lab, dict)],
    )


def device_kind(
    device: dict[str, Any], label_kinds: dict[str, str]
) -> tuple[str, bool]:
    """``(kind, set)``: from its kind label, else guessed from its name."""
    labels = set(device.get("labels") or [])
    for kind, label_id in label_kinds.items():
        if label_id in labels:
            return kind, True
    name = device.get("name_by_user") or device.get("name") or ""
    return guess_kind(str(name)), False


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


def station_entities(entities: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
    """``device_id -> {role: entity_id}`` for every IRK pairing station.

    A station is any device with a ``refresh_ble_identity`` button (the
    DerekSeaman/irk-capture ESPHome component).
    """
    found: dict[str, dict[str, str]] = {}
    for ent in entities:
        entity_id = str(ent.get("entity_id") or "")
        device_id = ent.get("device_id")
        if not device_id or ent.get("platform") != "esphome":
            continue
        for (prefix, suffix), role in STATION_ROLES.items():
            if entity_id.startswith(prefix) and entity_id.endswith(suffix):
                found.setdefault(device_id, {})[role] = entity_id
    return {d: roles for d, roles in found.items() if "refresh" in roles}


def _stations_view(snap: Snapshot) -> list[dict[str, Any]]:
    names = {d.get("id"): d for d in snap.devices}
    out = []
    for device_id, roles in station_entities(snap.entities).items():
        device = names.get(device_id, {})

        def state(role: str, roles: dict[str, str] = roles) -> str | None:
            entity_id = roles.get(role)
            return snap.states.get(entity_id, {}).get("state") if entity_id else None

        out.append(
            {
                "device_id": device_id,
                "name": device.get("name_by_user") or device.get("name") or device_id,
                "ble_name": state("name"),
                "advertising": state("advertising"),
                "status": state("status"),
                "online": state("refresh") not in (None, "unavailable"),
            }
        )
    out.sort(key=lambda s: str(s["name"]).casefold())
    return out


def build_view(snap: Snapshot) -> dict[str, Any]:
    """Build the page model: new devices first, then named ones, plus people."""
    trackers = _trackers(snap)
    owner: dict[str, list[str]] = {}
    for person in snap.persons:
        for tracker in person.get("device_trackers") or []:
            owner.setdefault(tracker, []).append(person["id"])
    label_kinds = snap.kind_label_ids()
    phones = []
    for device in snap.devices:
        device_id = device.get("id")
        if device_id not in trackers:
            continue
        tracker = trackers[device_id]
        state = snap.states.get(tracker, {}).get("state", "unknown")
        name_by_user = (device.get("name_by_user") or "").strip()
        kind, kind_set = device_kind(device, label_kinds)
        phones.append(
            {
                "device_id": device_id,
                "tracker": tracker,
                "name": name_by_user or device.get("name") or tracker,
                "named": bool(name_by_user),
                "kind": kind,
                "kind_set": kind_set,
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
    kind_of = {p["tracker"]: p["kind"] for p in phones}
    people = []
    for person in sorted(snap.persons, key=lambda p: str(p.get("name", "")).casefold()):
        linked = [t for t in person.get("device_trackers") or [] if t in kind_of]
        by_kind: dict[str, list[str]] = {}
        for tracker in linked:
            by_kind.setdefault(kind_of[tracker], []).append(tracker)
        people.append(
            {
                "id": person["id"],
                "name": person.get("name", ""),
                "phones": linked,
                # One device of each kind is fine; two of a kind is not.
                "conflicts": [
                    {"kind": k, "trackers": by_kind[k]}
                    for k in KINDS
                    if len(by_kind.get(k, [])) > 1
                ],
            }
        )
    return {
        "phones": phones,
        "people": people,
        "kinds": list(KINDS),
        "stations": _stations_view(snap),
    }


async def _kind_label_id(conn: Commands, snap: Snapshot, kind: str) -> str:
    """Return the label for ``kind``, creating it the first time."""
    existing = snap.kind_label_ids().get(kind)
    if existing:
        return existing
    spec = KIND_LABELS[kind]
    created = await conn.command(
        "config/label_registry/create",
        name=spec["name"],
        icon=spec["icon"],
        description=KIND_LABEL_DESCRIPTION,
    )
    label_id = (created or {}).get("label_id") if isinstance(created, dict) else None
    if not label_id:
        raise PairingError(f"Home Assistant didn't create the {spec['name']} label.")
    return str(label_id)


async def save(
    conn: Commands,
    device_id: str,
    name: str,
    person_id: str | None,
    kind: str | None = None,
) -> dict[str, Any]:
    """Rename the device, set its kind and link it to ``person_id`` (None = nobody).

    ``kind`` None leaves the kind label as it is.
    """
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
    if kind is not None and kind not in KINDS:
        raise PairingError("Pick phone, watch or tablet.")

    update: dict[str, Any] = {"name_by_user": name}
    if kind is not None:
        device = next(d for d in snap.devices if d.get("id") == device_id)
        current = list(device.get("labels") or [])
        label_kinds = snap.kind_label_ids()
        wanted_label = await _kind_label_id(conn, snap, kind)
        other_kinds = {v for k, v in label_kinds.items() if k != kind}
        labels = [lab for lab in current if lab not in other_kinds]
        if wanted_label not in labels:
            labels.append(wanted_label)
        if labels != current:
            update["labels"] = labels
    await conn.command("config/device_registry/update", device_id=device_id, **update)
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


async def station_action(
    conn: Commands, device_id: str, action: str, name: str | None = None
) -> dict[str, Any]:
    """Advertising on/off, a new address, or a new Bluetooth name."""
    snap = await read(conn)
    data: dict[str, Any]
    entity: str | None
    roles = station_entities(snap.entities).get(device_id)
    if roles is None:
        raise PairingError("That pairing station is no longer in Home Assistant.")
    if action in ("advertising_on", "advertising_off"):
        entity, domain, service, data = (
            roles.get("advertising"),
            "switch",
            "turn_on" if action == "advertising_on" else "turn_off",
            {},
        )
    elif action == "refresh":
        entity, domain, service, data = roles["refresh"], "button", "press", {}
    elif action == "rename":
        clean = (name or "").strip()
        if not STATION_NAME_RE.match(clean):
            raise PairingError(
                "Use 1 to 12 letters, numbers, spaces, - or _ for the Bluetooth name."
            )
        entity, domain, service, data = (
            roles.get("name"),
            "text",
            "set_value",
            {"value": clean},
        )
    else:
        raise PairingError("Unknown station action.")
    if entity is None:
        raise PairingError("This station's firmware doesn't offer that control.")
    await conn.command(
        "call_service",
        domain=domain,
        service=service,
        target={"entity_id": entity},
        service_data=data,
    )
    return build_view(await read(conn))
