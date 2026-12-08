from __future__ import annotations

from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from phone_pairing import service
from phone_pairing.ha import HomeAssistant, rest_base
from phone_pairing.web import PairingWeb

from .conftest import Rig

TRACKER_NEW = "device_tracker.private_ble_device_fabf11"
TRACKER_NAMED = "device_tracker.private_ble_device_0a1b2c"


def headers(rig: Rig) -> dict[str, str]:
    return {"X-CSRF": rig.page.token}


async def test_list_only_private_ble_devices_new_first(rig: Rig) -> None:
    resp = await rig.client.get("/api/phones")
    assert resp.status == 200
    body: dict[str, Any] = await resp.json()
    phones = body["phones"]
    assert [p["device_id"] for p in phones] == ["dev_new", "dev_named"]
    new, named = phones
    assert new == {
        "device_id": "dev_new",
        "tracker": TRACKER_NEW,
        "name": "Private BLE Device fabf11",
        "named": False,
        "kind": "phone",
        "kind_set": False,
        "state": "home",
        "person_ids": [],
        "entry_id": "entry_new",
        "paired_at": 1796578260.13,
    }
    assert named["named"] and named["person_ids"] == ["heather"]
    assert named["state"] == "not_home"
    people = {p["id"]: p for p in body["people"]}
    # Only Private BLE trackers count as linked phones (not the app tracker).
    assert people["heather"]["phones"] == [TRACKER_NAMED]
    assert [p["name"] for p in body["people"]] == [
        "Guest",
        "Heather Smith",
        "Jenna Smith",
    ]


async def test_new_devices_newest_first(rig: Rig) -> None:
    rig.fake.data["devices"].append(
        {
            "id": "dev_newer",
            "name": "Private BLE Device ffffff",
            "name_by_user": "",
            "config_entries": ["entry_newer"],
            "created_at": 1796578999.0,
        }
    )
    rig.fake.data["entities"].append(
        {
            "entity_id": "device_tracker.private_ble_device_ffffff",
            "platform": "private_ble_device",
            "device_id": "dev_newer",
        }
    )
    body = await (await rig.client.get("/api/phones")).json()
    assert [p["device_id"] for p in body["phones"]] == [
        "dev_newer",
        "dev_new",
        "dev_named",
    ]
    # No state yet -> "unknown".
    assert body["phones"][0]["state"] == "unknown"


async def test_save_renames_and_links_person(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_new",
        json={"name": "  Grandma's   iPhone ", "person_id": "jenna"},
        headers=headers(rig),
    )
    assert resp.status == 200
    dev = next(d for d in rig.fake.data["devices"] if d["id"] == "dev_new")
    assert dev["name_by_user"] == "Grandma's iPhone"
    persons = {p["id"]: p for p in rig.fake.data["persons"]}
    assert persons["jenna"]["device_trackers"] == [TRACKER_NEW]
    # Nobody else was touched.
    updated = [f["person_id"] for k, f in rig.fake.calls if k == "person/update"]
    assert updated == ["jenna"]
    body = await resp.json()
    assert body["phones"][0]["named"] is True


async def test_save_nobody_unlinks_and_keeps_other_trackers(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_named",
        json={"name": "Work phone", "person_id": None},
        headers=headers(rig),
    )
    assert resp.status == 200
    heather = next(p for p in rig.fake.data["persons"] if p["id"] == "heather")
    assert heather["device_trackers"] == ["device_tracker.heather_phone_app"]


async def test_save_moves_link_between_people(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_named",
        json={"name": "Shared iPad", "person_id": "guest"},
        headers=headers(rig),
    )
    assert resp.status == 200
    persons = {p["id"]: p for p in rig.fake.data["persons"]}
    assert TRACKER_NAMED not in persons["heather"]["device_trackers"]
    assert persons["guest"]["device_trackers"] == [TRACKER_NAMED]


@pytest.mark.parametrize(
    ("body", "status", "error"),
    [
        ({"name": "   ", "person_id": None}, 400, "Give the device a name."),
        ({"name": "x" * 81, "person_id": None}, 400, "under 80"),
        ({"name": "Ok", "person_id": "nobody-here"}, 400, "no longer exists"),
        ({"name": 5}, 400, "Bad request"),
        (["not", "a", "dict"], 400, "Bad request"),
    ],
)
async def test_save_rejects_bad_input(
    rig: Rig, body: Any, status: int, error: str
) -> None:
    resp = await rig.client.post("/api/phones/dev_new", json=body, headers=headers(rig))
    assert resp.status == status
    assert error in (await resp.json())["error"]
    assert not any(k.endswith("update") for k, _ in rig.fake.calls)


async def test_save_unknown_device(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_other", json={"name": "Light"}, headers=headers(rig)
    )
    assert resp.status == 400
    assert "no longer" in (await resp.json())["error"]


async def test_post_needs_csrf(rig: Rig) -> None:
    resp = await rig.client.post("/api/phones/dev_new", json={"name": "A"})
    assert resp.status == 403
    resp = await rig.client.post(
        "/api/phones/dev_new", json={"name": "A"}, headers={"X-CSRF": "wrong"}
    )
    assert resp.status == 403


async def test_remove_unlinks_and_deletes_entry(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_named/remove", json={}, headers=headers(rig)
    )
    assert resp.status == 200
    heather = next(p for p in rig.fake.data["persons"] if p["id"] == "heather")
    assert heather["device_trackers"] == ["device_tracker.heather_phone_app"]
    assert ("DELETE entry", {"entry_id": "entry_named"}) in rig.fake.calls
    body = await resp.json()
    assert [p["device_id"] for p in body["phones"]] == ["dev_new"]


async def test_home_assistant_error_is_502(rig: Rig) -> None:
    rig.fake.fail = "person/list"
    resp = await rig.client.get("/api/phones")
    assert resp.status == 502
    assert "forced failure" in (await resp.json())["error"]


async def test_bad_token_is_502(rig: Rig) -> None:
    rig.page.ha = HomeAssistant(rig.page.ha.url, "wrong")
    resp = await rig.client.get("/api/phones")
    assert resp.status == 502
    assert "refused the token" in (await resp.json())["error"]


async def test_index_has_boot_and_ingress_base(rig: Rig) -> None:
    resp = await rig.client.get(
        "/", headers={"X-Ingress-Path": "/api/hassio_ingress/abc/"}
    )
    text = await resp.text()
    assert resp.status == 200
    assert "/api/hassio_ingress/abc" in text
    assert rig.page.token in text
    assert "9.9.9" in text
    assert resp.headers["Cache-Control"] == "no-store"


async def test_only_ingress_proxy_allowed() -> None:
    page = PairingWeb(HomeAssistant("ws://127.0.0.1:1/api/websocket", "t"), "1")
    client = TestClient(TestServer(page.app))
    await client.start_server()
    try:
        resp = await client.get("/")
        assert resp.status == 403
    finally:
        await client.close()


def test_rest_base() -> None:
    assert rest_base("ws://supervisor/core/websocket") == "http://supervisor/core/api"
    assert rest_base("ws://host:8123/api/websocket") == "http://host:8123/api"
    assert rest_base("wss://h/api/websocket") == "https://h/api"
    with pytest.raises(ValueError, match="Not a websocket"):
        rest_base("ws://h/api/other")


_ = web


async def test_station_in_view(rig: Rig) -> None:
    body = await (await rig.client.get("/api/phones")).json()
    assert body["stations"] == [
        {
            "device_id": "dev_station",
            "name": "IRK Capture",
            "ble_name": "WoodbinePair",
            "advertising": "on",
            "status": "advertising",
            "online": True,
        }
    ]


@pytest.mark.parametrize(
    ("body", "service", "entity", "data"),
    [
        (
            {"action": "advertising_off"},
            "turn_off",
            "switch.irk_capture_ble_advertising",
            {},
        ),
        (
            {"action": "advertising_on"},
            "turn_on",
            "switch.irk_capture_ble_advertising",
            {},
        ),
        ({"action": "refresh"}, "press", "button.irk_capture_refresh_ble_identity", {}),
        (
            {"action": "rename", "name": " Woodbine_2 "},
            "set_value",
            "text.irk_capture_ble_device_name",
            {"value": "Woodbine_2"},
        ),
    ],
)
async def test_station_actions(
    rig: Rig, body: dict[str, Any], service: str, entity: str, data: dict[str, Any]
) -> None:
    resp = await rig.client.post(
        "/api/stations/dev_station", json=body, headers=headers(rig)
    )
    assert resp.status == 200
    call = next(f for k, f in rig.fake.calls if k == "call_service")
    assert call["service"] == service
    assert call["target"] == {"entity_id": entity}
    assert call["service_data"] == data


@pytest.mark.parametrize(
    ("device", "body", "error"),
    [
        ("dev_station", {"action": "rename", "name": "Woodbine-Pair1"}, "1 to 12"),
        ("dev_station", {"action": "rename", "name": "Bad!"}, "1 to 12"),
        ("dev_station", {"action": "explode"}, "Unknown station action"),
        ("dev_new", {"action": "refresh"}, "no longer in Home Assistant"),
    ],
)
async def test_station_rejects(
    rig: Rig, device: str, body: dict[str, Any], error: str
) -> None:
    resp = await rig.client.post(
        f"/api/stations/{device}", json=body, headers=headers(rig)
    )
    assert resp.status == 400
    assert error in (await resp.json())["error"]
    assert not any(k == "call_service" for k, _ in rig.fake.calls)


async def test_large_home_assistant_answers(rig: Rig) -> None:
    # A real install's get_states is well over aiohttp's 4 MiB default.
    rig.fake.data["states"] += [
        {"entity_id": f"sensor.filler_{i}", "state": "x" * 1000} for i in range(6000)
    ]
    resp = await rig.client.get("/api/phones")
    assert resp.status == 200
    assert len((await resp.json())["phones"]) == 2


# --- Device kinds (phone / watch / tablet) ---------------------------------

TRACKER_WATCH = "device_tracker.private_ble_device_77aa77"


def add_watch(rig: Rig, name: str = "Heather's Apple Watch", **extra: Any) -> None:
    rig.fake.data["devices"].append(
        {
            "id": "dev_watch",
            "name": "Private BLE Device 77aa77",
            "name_by_user": name,
            "config_entries": ["entry_watch"],
            "created_at": 1796600000.0,
            **extra,
        }
    )
    rig.fake.data["entities"].append(
        {
            "entity_id": TRACKER_WATCH,
            "platform": "private_ble_device",
            "device_id": "dev_watch",
        }
    )
    rig.fake.data["persons"][0]["device_trackers"].append(TRACKER_WATCH)


@pytest.mark.parametrize(
    ("name", "kind"),
    [
        ("Heather's Apple Watch", "watch"),
        ("Jenna's watch", "watch"),
        ("Eleanor’s iPad", "tablet"),  # noqa: RUF001 (curly apostrophe, as in real names)
        ("Kitchen tablet", "tablet"),
        ("Heather’s iPhone", "phone"),  # noqa: RUF001
        ("Private BLE Device fabf11", "phone"),
        ("Stopwatch phone", "phone"),
    ],
)
def test_guess_kind(name: str, kind: str) -> None:
    assert service.guess_kind(name) == kind


async def test_phone_and_watch_is_not_a_conflict(rig: Rig) -> None:
    add_watch(rig)
    body = await (await rig.client.get("/api/phones")).json()
    heather = next(p for p in body["people"] if p["id"] == "heather")
    assert heather["phones"] == [TRACKER_NAMED, TRACKER_WATCH]
    assert heather["conflicts"] == []
    watch = next(p for p in body["phones"] if p["device_id"] == "dev_watch")
    assert (watch["kind"], watch["kind_set"]) == ("watch", False)
    assert body["kinds"] == ["phone", "watch", "tablet"]


async def test_two_phones_is_a_conflict(rig: Rig) -> None:
    # Labelled Phone, so the name ("…Watch") doesn't matter.
    rig.fake.data["labels"].append({"label_id": "phone", "name": "Phone"})
    add_watch(rig, name="Old Watch phone", labels=["phone"])
    body = await (await rig.client.get("/api/phones")).json()
    heather = next(p for p in body["people"] if p["id"] == "heather")
    assert heather["conflicts"] == [
        {"kind": "phone", "trackers": [TRACKER_NAMED, TRACKER_WATCH]}
    ]


async def test_two_watches_is_a_conflict(rig: Rig) -> None:
    add_watch(rig)
    rig.fake.data["devices"][2]["name_by_user"] = "Heather's old Watch"
    body = await (await rig.client.get("/api/phones")).json()
    heather = next(p for p in body["people"] if p["id"] == "heather")
    assert [c["kind"] for c in heather["conflicts"]] == ["watch"]


async def test_save_kind_creates_label_and_keeps_others(rig: Rig) -> None:
    add_watch(rig, labels=["llm"])
    resp = await rig.client.post(
        "/api/phones/dev_watch",
        json={"name": "Heather's Apple Watch", "kind": "watch", "person_id": "heather"},
        headers=headers(rig),
    )
    assert resp.status == 200
    created = [f for k, f in rig.fake.calls if k == "config/label_registry/create"]
    assert created == [
        {
            "name": "Watch",
            "icon": "mdi:watch",
            "description": service.KIND_LABEL_DESCRIPTION,
        }
    ]
    dev = next(d for d in rig.fake.data["devices"] if d["id"] == "dev_watch")
    assert dev["labels"] == ["llm", "watch"]
    watch = next(
        p for p in (await resp.json())["phones"] if p["device_id"] == "dev_watch"
    )
    assert (watch["kind"], watch["kind_set"]) == ("watch", True)
    # Linking a watch alongside the phone left the phone linked.
    heather = next(p for p in rig.fake.data["persons"] if p["id"] == "heather")
    assert TRACKER_NAMED in heather["device_trackers"]


async def test_save_kind_switches_label_and_reuses_existing(rig: Rig) -> None:
    rig.fake.data["labels"] += [
        {"label_id": "watch_label", "name": "watch"},
        {"label_id": "tablet", "name": "Tablet"},
    ]
    add_watch(rig, labels=["watch_label", "llm"])
    resp = await rig.client.post(
        "/api/phones/dev_watch",
        json={"name": "Eleanor's iPad", "kind": "tablet", "person_id": None},
        headers=headers(rig),
    )
    assert resp.status == 200
    assert not any(k == "config/label_registry/create" for k, _ in rig.fake.calls)
    dev = next(d for d in rig.fake.data["devices"] if d["id"] == "dev_watch")
    assert dev["labels"] == ["llm", "tablet"]


async def test_save_without_kind_leaves_labels(rig: Rig) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_new", json={"name": "Grandma's iPhone"}, headers=headers(rig)
    )
    assert resp.status == 200
    update = next(f for k, f in rig.fake.calls if k == "config/device_registry/update")
    assert "labels" not in update


@pytest.mark.parametrize("kind", ["toaster", 5])
async def test_save_rejects_bad_kind(rig: Rig, kind: Any) -> None:
    resp = await rig.client.post(
        "/api/phones/dev_new",
        json={"name": "A", "kind": kind},
        headers=headers(rig),
    )
    assert resp.status == 400
    assert not any(k.endswith("update") for k, _ in rig.fake.calls)
