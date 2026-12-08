"""What the page shows and what Save/Remove do.

A "phone" is a device of the ``private_ble_device`` integration (one per
captured IRK; phones, watches and iPads alike). It is *named* once
``name_by_user`` is set.

Each device has a *kind*: phone, work phone, watch or tablet, stored as a
Home Assistant label on the device ("Phone", "Work phone", "Watch",
"Tablet") so automations can read it; a device without one is guessed from
its name.

Each device has at most one *owner*, stored as an "Owner: <name>" label on
the device. Only a **phone** is also *linked* (put in the owner's
``device_trackers``), because Home Assistant marks a person home while any
linked Bluetooth tracker is home: a watch on its charger, a work phone or an
iPad left at home would keep them "home" all day. Watches, work phones and
tablets are owner-only, for room logic to read (``ROOM_PRIORITY``). One
device of each kind per owner; two of a kind is what the warning is for.

A *car* is an ``ibeacon`` device (a beacon powered by the car) claimed on
the page: it gets the "Car" kind label and its primary driver's owner label,
and is never linked (a car parked at home says nothing about who is home).
Unclaimed iBeacons are listed separately so a car can be claimed; removing
a car only takes its labels off (the iBeacon integration still tracks it).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import re
from typing import Any, Protocol

DOMAIN = "private_ble_device"
BEACON_DOMAIN = "ibeacon"
#: Tesla's own iBeacon UUID: a Tesla advertises it itself (named "S<hex>C").
TESLA_UUID = "74278bda-b644-4520-8f0c-720eaf059935"
#: Unclaimed beacons unavailable longer than this were passers-by: hidden.
STALE_BEACON = timedelta(days=7)
MAX_NAME = 80
#: The IRK capture component keeps at most 12 of these characters.
STATION_NAME_RE = re.compile(r"^[A-Za-z0-9 _-]{1,12}$")
#: Device kinds, in the order the page offers them.
KINDS = ("phone", "work_phone", "watch", "tablet", "car")
CAR = "car"
#: The label that marks each kind (matched by name, case ignored).
KIND_LABELS = {
    "phone": {"name": "Phone", "icon": "mdi:cellphone"},
    "work_phone": {"name": "Work phone", "icon": "mdi:cellphone-key"},
    "watch": {"name": "Watch", "icon": "mdi:watch"},
    "tablet": {"name": "Tablet", "icon": "mdi:tablet"},
    "car": {"name": "Car", "icon": "mdi:car"},
}
KIND_LABEL_DESCRIPTION = (
    "Device kind for Phone Pairing (Private BLE Device). One of each kind "
    "may be linked to a person."
)
#: Owner labels carry this tag (with the person's id) in their description,
#: so they're found even if the person or label is renamed.
OWNER_TAG_RE = re.compile(r"\[phone-pairing owner ([^\]\s]+)\]")
#: Only this kind goes into a person's device_trackers (decides home/away).
HOME_AWAY_KIND = "phone"
#: Which owned device a person's room follows, best first (Heather,
#: 2026-12-08): a watch that moved recently (worn), then the personal phone,
#: then the work phone, then an iPad. Room logic isn't built yet; the page
#: model carries this so it has one source.
ROOM_PRIORITY = ("watch_moving", "phone", "work_phone", "tablet")
#: Home Assistant's named label colours offered for people (the owner
#: label's ``color``; the floor plan dashboard reads the same field).
PERSON_COLORS = (
    "red",
    "pink",
    "purple",
    "deep-purple",
    "indigo",
    "blue",
    "light-blue",
    "cyan",
    "teal",
    "green",
    "light-green",
    "lime",
    "amber",
    "orange",
    "deep-orange",
    "brown",
    "blue-grey",
)
#: First-name defaults Heather has already seen on the floor plan.
DEFAULT_COLORS = {
    "adeline": "blue",
    "eleanor": "deep-orange",
    "heather": "purple",
    "jenna": "green",
}


def default_color(name: str) -> str | None:
    """Return the default colour for a person's first name, if there is one."""
    first = (name.split() or [""])[0].casefold()
    return DEFAULT_COLORS.get(first)


_WATCH_RE = re.compile(r"\bwatch", re.IGNORECASE)
_TABLET_RE = re.compile(r"\b(ipad|tablet)", re.IGNORECASE)
_WORK_RE = re.compile(r"\bwork\b", re.IGNORECASE)


def guess_kind(name: str) -> str:
    """Kind from a device name: "…Watch" -> watch, "…iPad" -> tablet, "Work…" -> work_phone."""
    if _WATCH_RE.search(name):
        return "watch"
    if _TABLET_RE.search(name):
        return "tablet"
    if _WORK_RE.search(name):
        return "work_phone"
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

    def owner_colors(self) -> dict[str, str]:
        """``person_id -> colour`` from their owner label (when set)."""
        by_id = {str(lab.get("label_id")): lab for lab in self.labels}
        return {
            pid: str(by_id[lid]["color"])
            for pid, lid in self.owner_label_ids().items()
            if by_id.get(lid, {}).get("color")
        }

    def owner_label_ids(self) -> dict[str, str]:
        """``person_id -> label_id`` for the owner labels that exist."""
        found: dict[str, str] = {}
        for lab in self.labels:
            match = OWNER_TAG_RE.search(str(lab.get("description") or ""))
            if match and lab.get("label_id"):
                found.setdefault(match.group(1), str(lab["label_id"]))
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


def _trackers(snap: Snapshot, platform: str = DOMAIN) -> dict[str, str]:
    """``device_id -> device_tracker entity_id`` for Private BLE Device."""
    found: dict[str, str] = {}
    for ent in snap.entities:
        entity_id = ent.get("entity_id") or ""
        if (
            ent.get("platform") == platform
            and entity_id.startswith("device_tracker.")
            and ent.get("device_id")
        ):
            found[ent["device_id"]] = entity_id
    return found


def _movement_sensors(snap: Snapshot) -> dict[str, str]:
    """``device_tracker -> Bermuda area sensor`` for the same device.

    Bermuda keys its Area sensor by the same address Private BLE Device uses
    for its tracker (``<address>_device_tracker``). The address is the IRK,
    so it is matched here and never sent to the page.
    """
    areas = {
        str(ent.get("unique_id")): str(ent["entity_id"])
        for ent in snap.entities
        if ent.get("platform") == "bermuda"
        and str(ent.get("entity_id") or "").startswith("sensor.")
        and ent.get("unique_id")
    }
    found: dict[str, str] = {}
    for ent in snap.entities:
        unique_id = str(ent.get("unique_id") or "")
        if ent.get("platform") == DOMAIN and unique_id.endswith("_device_tracker"):
            area = areas.get(unique_id.removesuffix("_device_tracker"))
            if area:
                found[str(ent["entity_id"])] = area
    return found


def _movement(snap: Snapshot, tracker: str, sensors: dict[str, str]) -> dict[str, Any]:
    """Return when the device last moved, and whether it is heard now.

    Moved = its last room change (Bermuda's Area sensor), else its last
    home/away change. ``seen`` is False while Bermuda can't hear it; then
    ``moved_at`` is when it went quiet.
    """
    area = snap.states.get(sensors.get(tracker, ""), {})
    if area:
        seen = area.get("state") not in {"unknown", "unavailable", None}
        return {"moved_at": area.get("last_changed"), "seen": seen}
    state = snap.states.get(tracker, {})
    return {"moved_at": state.get("last_changed"), "seen": True}


def _stale(state: dict[str, Any]) -> bool:
    """Return True for a beacon unavailable for longer than ``STALE_BEACON``."""
    if state.get("state") != "unavailable":
        return False
    try:
        since = datetime.fromisoformat(str(state.get("last_changed")))
    except ValueError:
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=UTC)
    return datetime.now(UTC) - since > STALE_BEACON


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
    beacons = _trackers(snap, BEACON_DOMAIN)
    sensors = _movement_sensors(snap)
    # iBeacon unique ids are "<uuid>_<major>_<minor>_<mac>".
    beacon_uuids = {
        str(ent["entity_id"]): str(ent.get("unique_id") or "").split("_")[0].lower()
        for ent in snap.entities
        if ent.get("platform") == BEACON_DOMAIN and ent.get("entity_id")
    }
    linked_to: dict[str, list[str]] = {}
    for person in snap.persons:
        for tracker in person.get("device_trackers") or []:
            linked_to.setdefault(tracker, []).append(person["id"])
    label_owner = {v: k for k, v in snap.owner_label_ids().items()}
    person_ids = {p["id"] for p in snap.persons}
    label_kinds = snap.kind_label_ids()
    phones = []
    unclaimed = []
    for device in snap.devices:
        device_id = str(device.get("id") or "")
        beacon = device_id not in trackers
        tracker = beacons.get(device_id) if beacon else trackers[device_id]
        if tracker is None:
            continue
        state = snap.states.get(tracker, {}).get("state", "unknown")
        name_by_user = (device.get("name_by_user") or "").strip()
        kind, kind_set = device_kind(device, label_kinds)
        owners = [
            label_owner[lab]
            for lab in device.get("labels") or []
            if lab in label_owner and label_owner[lab] in person_ids
        ]
        if beacon:
            if kind != CAR or not kind_set:
                if not _stale(snap.states.get(tracker, {})):
                    unclaimed.append(
                        {
                            "device_id": device_id,
                            "tracker": tracker,
                            "name": name_by_user or device.get("name") or tracker,
                            "state": state,
                            "tesla": beacon_uuids.get(tracker) == TESLA_UUID,
                            **_movement(snap, tracker, sensors),
                        }
                    )
                continue
            # A claimed car always shows under Tracked, named or not.
            name_by_user = name_by_user or str(device.get("name") or tracker)
        # Linked before 0.3.0 (no owner label yet) still counts as owned.
        owners += [pid for pid in linked_to.get(tracker, []) if pid not in owners]
        phones.append(
            {
                "device_id": device_id,
                "tracker": tracker,
                "name": name_by_user or device.get("name") or tracker,
                "named": bool(name_by_user),
                "kind": kind,
                "kind_set": kind_set,
                "source": BEACON_DOMAIN if beacon else DOMAIN,
                "state": state,
                **_movement(snap, tracker, sensors),
                "person_ids": owners,
                # In a person's device_trackers: decides their home/away.
                "linked": bool(linked_to.get(tracker)),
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
    colors = snap.owner_colors()
    people = []
    for person in sorted(snap.persons, key=lambda p: str(p.get("name", "")).casefold()):
        owned = [p for p in phones if person["id"] in p["person_ids"]]
        by_kind: dict[str, list[str]] = {}
        for phone in owned:
            if phone["kind"] != CAR:  # a driver can have more than one car
                by_kind.setdefault(phone["kind"], []).append(phone["tracker"])
        people.append(
            {
                "id": person["id"],
                "name": person.get("name", ""),
                # Their owner label's colour, else the default it will get.
                "color": colors.get(person["id"])
                or default_color(str(person.get("name") or "")),
                "phones": [p["tracker"] for p in owned],
                "linked": [p["tracker"] for p in owned if p["linked"]],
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
        "beacons": sorted(unclaimed, key=lambda b: str(b["name"]).casefold()),
        "people": people,
        "kinds": list(KINDS),
        "home_away_kind": HOME_AWAY_KIND,
        "colors": list(PERSON_COLORS),
        "room_priority": list(ROOM_PRIORITY),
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


async def _owner_label_id(conn: Commands, snap: Snapshot, person_id: str) -> str:
    """Return the owner label for ``person_id``, creating it the first time."""
    existing = snap.owner_label_ids().get(person_id)
    if existing:
        return existing
    person = next(p for p in snap.persons if p["id"] == person_id)
    name = str(person.get("name") or person_id)
    extra = {"color": c} if (c := default_color(name)) else {}
    created = await conn.command(
        "config/label_registry/create",
        name=f"Owner: {name}",
        icon="mdi:account-tag",
        **extra,
        description=(
            f"Devices {name} carries or wears (Phone Pairing). "
            f"[phone-pairing owner {person_id}]"
        ),
    )
    label_id = (created or {}).get("label_id") if isinstance(created, dict) else None
    if not label_id:
        raise PairingError(f"Home Assistant didn't create the owner label for {name}.")
    snap.labels.append(dict(created))
    return str(label_id)


def _tracker_and_kind(
    snap: Snapshot, device_id: str, kind: str | None
) -> tuple[str, str | None]:
    """Return the device's tracker and kind (always Car for an iBeacon)."""
    tracker = _trackers(snap).get(device_id)
    beacon = _trackers(snap, BEACON_DOMAIN).get(device_id)
    if tracker is None and beacon is not None:
        # An iBeacon is only ever a car; saving it is what claims it.
        if kind not in {None, CAR}:
            raise PairingError("A beacon can only be a car.")
        return beacon, CAR
    if kind == CAR:
        raise PairingError("Car is for car beacons; pick phone, watch or tablet.")
    if tracker is None:
        raise PairingError("That device is no longer in Private BLE Device.")
    return tracker, kind


def _check_save(  # noqa: PLR0917
    snap: Snapshot,
    device: dict[str, Any],
    persons: dict[str, dict[str, Any]],
    person_id: str | None,
    kind: str | None,
    color: str | None,
) -> None:
    """Raise if a save is missing a required kind or colour."""
    if kind is not None and kind not in KINDS:
        raise PairingError("Pick phone, work phone, watch, tablet or car.")
    if color is not None and color not in PERSON_COLORS:
        raise PairingError("Pick one of the colours shown.")
    if kind is None and not (device.get("name_by_user") or "").strip():
        raise PairingError("Choose a kind.")
    if (
        person_id is not None
        and color is None
        and person_id not in snap.owner_colors()
        and not default_color(str(persons[person_id].get("name") or ""))
    ):
        raise PairingError(f"Pick a colour for {persons[person_id].get('name')}.")


async def save(
    conn: Commands,
    device_id: str,
    name: str,
    person_id: str | None,
    *,
    kind: str | None = None,
    color: str | None = None,
) -> dict[str, Any]:
    """Rename the device, set its kind and owner (``person_id``; None = nobody).

    ``kind`` None leaves the kind label as it is; a device being named for
    the first time must get one. ``color`` sets the owner's colour, and is
    required when the owner has none yet (no default for their name). Only a phone is also put in
    the owner's ``device_trackers``; every other kind is taken out of all.
    """
    name = " ".join(name.split())
    if not name:
        raise PairingError("Give the device a name.")
    if len(name) > MAX_NAME:
        raise PairingError(f"Keep the name under {MAX_NAME} characters.")
    snap = await read(conn)
    tracker, kind = _tracker_and_kind(snap, device_id, kind)
    persons = {p["id"]: p for p in snap.persons}
    if person_id is not None and person_id not in persons:
        raise PairingError("That person no longer exists.")
    device = next(d for d in snap.devices if d.get("id") == device_id)
    _check_save(snap, device, persons, person_id, kind, color)

    current = list(device.get("labels") or [])
    label_kinds = snap.kind_label_ids()
    effective = kind or device_kind(device, label_kinds)[0]
    labels = list(current)
    if kind is not None:
        wanted_kind = await _kind_label_id(conn, snap, kind)
        labels = [lab for lab in labels if lab not in set(label_kinds.values())]
        labels.append(wanted_kind)
    owner_labels = set(snap.owner_label_ids().values())
    labels = [lab for lab in labels if lab not in owner_labels]
    if person_id is not None:
        owner_label = await _owner_label_id(conn, snap, person_id)
        labels.append(owner_label)
        if color is not None:
            await conn.command(
                "config/label_registry/update", label_id=owner_label, color=color
            )
    update: dict[str, Any] = {"name_by_user": name}
    if labels != current:
        update["labels"] = labels
    await conn.command("config/device_registry/update", device_id=device_id, **update)
    link_to = person_id if effective == HOME_AWAY_KIND else None
    for pid, person in persons.items():
        trackers_now = list(person.get("device_trackers") or [])
        wanted = [t for t in trackers_now if t != tracker]
        if pid == link_to:
            wanted.append(tracker)
        if wanted != trackers_now:
            await conn.command("person/update", person_id=pid, device_trackers=wanted)
    return build_view(await read(conn))


async def set_color(conn: Commands, person_id: str, color: str) -> dict[str, Any]:
    """Set a person's colour on their owner label (created if needed)."""
    if color not in PERSON_COLORS:
        raise PairingError("Pick one of the colours shown.")
    snap = await read(conn)
    if person_id not in {p["id"] for p in snap.persons}:
        raise PairingError("That person no longer exists.")
    label_id = await _owner_label_id(conn, snap, person_id)
    await conn.command("config/label_registry/update", label_id=label_id, color=color)
    return build_view(await read(conn))


async def migrate(conn: Commands) -> list[str]:
    """Bring links made before 0.3.0 in line; run once at app start.

    Every Private BLE device in a person's ``device_trackers`` gets that
    person's owner label. One whose kind isn't a phone (a watch, work phone
    or tablet) is then taken out of ``device_trackers``, so it no longer
    decides home/away. Returns one line per change, for the log.
    """
    snap = await read(conn)
    changes: list[str] = []
    names = {p["id"]: str(p.get("name") or "") for p in snap.persons}
    colors = snap.owner_colors()
    for pid, label_id in snap.owner_label_ids().items():
        color = default_color(names.get(pid, ""))
        if pid in names and pid not in colors and color:
            await conn.command(
                "config/label_registry/update", label_id=label_id, color=color
            )
            changes.append(f"{names[pid]}: colour set to {color}")
    device_of = {t: d for d, t in _trackers(snap).items()}
    devices = {d.get("id"): d for d in snap.devices}
    label_kinds = snap.kind_label_ids()
    for person in snap.persons:
        current = list(person.get("device_trackers") or [])
        keep = list(current)
        for tracker in current:
            device = devices.get(device_of.get(tracker))
            if device is None:
                continue
            name = device.get("name_by_user") or device.get("name") or tracker
            owner_label = await _owner_label_id(conn, snap, person["id"])
            labels = list(device.get("labels") or [])
            if owner_label not in labels:
                labels.append(owner_label)
                await conn.command(
                    "config/device_registry/update",
                    device_id=device["id"],
                    labels=labels,
                )
                device["labels"] = labels
                changes.append(f"{name}: owner set to {person.get('name')}")
            kind = device_kind(device, label_kinds)[0]
            if kind != HOME_AWAY_KIND:
                keep.remove(tracker)
                changes.append(
                    f"{name} ({kind.replace('_', ' ')}) no longer decides "
                    f"{person.get('name')}'s home/away"
                )
        if keep != current:
            await conn.command(
                "person/update", person_id=person["id"], device_trackers=keep
            )
    return changes


async def remove(conn: Commands, device_id: str) -> dict[str, Any]:
    """Unlink the device from everyone and delete its Private BLE Device entry."""
    snap = await read(conn)
    tracker = _trackers(snap).get(device_id)
    device = next((d for d in snap.devices if d.get("id") == device_id), None)
    if tracker is None and device and device_id in _trackers(snap, BEACON_DOMAIN):
        # A car: take its Car and owner labels off; the beacon stays tracked
        # by the iBeacon integration and goes back to the unclaimed list.
        ours = set(snap.kind_label_ids().values()) | set(
            snap.owner_label_ids().values()
        )
        labels = [lab for lab in device.get("labels") or [] if lab not in ours]
        await conn.command(
            "config/device_registry/update", device_id=device_id, labels=labels
        )
        return build_view(await read(conn))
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
