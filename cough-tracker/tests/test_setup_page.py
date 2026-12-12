"""Setup page: options merge/validation, stream URL secrecy, live gate check, API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from aiohttp.test_utils import TestClient, TestServer
import pytest

from cough_tracker.config import ConfigError
from cough_tracker.setup_page import (
    SetupDeps,
    check_gate,
    create_app,
    entity_lists,
    merge_options,
    public_options,
)

SECRET = "rtsp://user:pw@192.0.2.1:7447/abc"
SAVED: dict[str, Any] = {
    "rooms": [
        {
            "name": "Nursery",
            "enabled": True,
            "stream_url": SECRET,
            "gate": "binary_sensor.door=off, media_player.hatch=playing",
        },
        {
            "name": "Den",
            "camera_entity": "camera.den",
            "gate": "cover.den_shade=closed",
        },
    ],
    "cough_threshold": 0.25,
    "pause_grace_minutes": 10,
    "episode_gap_seconds": 30,
    "night_starts": "16:00",
    "night_ends": "04:00",
    "keep_days": 90,
    "log_level": "info",
}
STATES: list[dict[str, Any]] = [
    {
        "entity_id": "camera.den",
        "state": "idle",
        "attributes": {"friendly_name": "Den cam"},
    },
    {
        "entity_id": "binary_sensor.door",
        "state": "off",
        "attributes": {"friendly_name": "Door", "device_class": "door"},
    },
    {
        "entity_id": "media_player.hatch",
        "state": "idle",
        "attributes": {"friendly_name": "Hatch"},
    },
    {"entity_id": "cover.den_shade", "state": "closed", "attributes": {}},
    {"entity_id": "automation.x", "state": "on", "attributes": {}},
]


def test_public_options_hide_the_stream_url() -> None:
    out = public_options(SAVED)
    assert SECRET not in json.dumps(out)
    assert out["rooms"][0]["stream_url_set"] is True
    assert out["rooms"][1]["stream_url_set"] is False
    assert [r["id"] for r in out["rooms"]] == [0, 1]


def test_merge_keeps_replaces_or_clears_the_stream_url() -> None:
    sent = public_options(SAVED)
    assert merge_options(SAVED, sent)["rooms"][0]["stream_url"] == SECRET
    sent["rooms"][0]["stream_url"] = "rtsp://192.0.2.9/new"
    assert (
        merge_options(SAVED, sent)["rooms"][0]["stream_url"] == "rtsp://192.0.2.9/new"
    )
    sent = public_options(SAVED)
    sent["rooms"][0].update(clear_stream_url=True, camera_entity="camera.den")
    assert "stream_url" not in merge_options(SAVED, sent)["rooms"][0]


def test_merge_validates_like_start_up() -> None:
    sent = public_options(SAVED)
    sent["rooms"][1]["gate"] = ""
    with pytest.raises(ConfigError, match="at least one gate condition"):
        merge_options(SAVED, sent)
    sent = public_options(SAVED)
    sent["rooms"][1]["name"] = "Nursery"
    with pytest.raises(ConfigError, match="same name"):
        merge_options(SAVED, sent)


def test_check_gate_reports_each_condition() -> None:
    by_id = {s["entity_id"]: s for s in STATES}
    res = check_gate(
        "binary_sensor.door=off, media_player.hatch=playing, cover.gone=closed", by_id
    )
    assert [c["met"] for c in res["conditions"]] == [True, False, False]
    assert res["conditions"][2]["missing"] is True
    assert res["open"] is False
    assert check_gate("binary_sensor.door=off", by_id)["open"] is True
    assert check_gate("", by_id)["open"] is False
    assert check_gate("nonsense", by_id)["error"]


def test_entity_lists_split_cameras_from_gate_entities() -> None:
    lists = entity_lists(STATES)
    assert [c["entity_id"] for c in lists["cameras"]] == ["camera.den"]
    ids = [e["entity_id"] for e in lists["entities"]]
    assert "automation.x" not in ids
    assert "binary_sensor.door" in ids
    assert (
        next(e for e in lists["entities"] if e["entity_id"] == "binary_sensor.door")[
            "device_class"
        ]
        == "door"
    )


async def _client(
    tmp_path: Path,
    saved: list[dict[str, Any]],
    restarts: list[int],
    peers: tuple[str, ...] = ("127.0.0.1",),
) -> TestClient[Any, Any]:
    path = tmp_path / "options.json"
    path.write_text(json.dumps(SAVED))

    async def read_states() -> list[dict[str, Any]]:
        return STATES

    async def write(options: dict[str, Any]) -> None:
        saved.append(options)

    async def restart() -> None:
        restarts.append(1)

    client: TestClient[Any, Any] = TestClient(
        TestServer(create_app(SetupDeps(path, read_states, write, restart, peers)))
    )
    await client.start_server()
    return client


async def test_api_round_trip(tmp_path: Path) -> None:
    saved: list[dict[str, Any]] = []
    restarts: list[int] = []
    client = await _client(tmp_path, saved, restarts)
    try:
        page = await client.get("/")
        assert page.status == 200
        assert "Cough Tracker setup" in await page.text()
        state = await (await client.get("/api/state")).json()
        assert SECRET not in json.dumps(state)
        assert state["cameras"][0]["entity_id"] == "camera.den"
        check = await (
            await client.post("/api/check", json={"rooms": ["binary_sensor.door=off"]})
        ).json()
        assert check["rooms"][0]["open"] is True
        bad = await client.post("/api/save", json={**state["options"], "rooms": []})
        assert bad.status == 400
        ok = await client.post("/api/save", json=state["options"])
        assert (await ok.json())["ok"] is True
        assert saved[0]["rooms"][0]["stream_url"] == SECRET
    finally:
        await client.close()


async def test_only_the_ingress_proxy_may_connect(tmp_path: Path) -> None:
    client = await _client(tmp_path, [], [], peers=("172.30.32.2",))
    try:
        assert (await client.get("/api/state")).status == 403
    finally:
        await client.close()


def test_merge_keeps_keep_listening_and_microphone() -> None:
    sent = {
        "rooms": [
            {
                "name": "Playroom",
                "gate": "binary_sensor.door=off",
                "keep_listening": "binary_sensor.door=off",
                "microphone": "switch.playroom_mic_cough_tracker_stream",
                "clear_stream_url": True,
            }
        ]
    }
    room = merge_options({}, sent)["rooms"][0]
    assert room["keep_listening"] == "binary_sensor.door=off"
    assert room["microphone"] == "switch.playroom_mic_cough_tracker_stream"
    assert "camera_entity" not in room and "stream_url" not in room


def test_microphones_are_listed_by_device_name() -> None:
    lists = entity_lists(
        [
            {
                "entity_id": "switch.playroom_mic_cough_tracker_stream",
                "state": "off",
                "attributes": {"friendly_name": "Playroom Mic Cough Tracker stream"},
            },
            {"entity_id": "switch.lamp", "state": "on", "attributes": {}},
        ]
    )
    assert [m["name"] for m in lists["microphones"]] == ["Playroom Mic"]
    assert [e["entity_id"] for e in lists["entities"]] == ["switch.lamp"]


def test_merge_keeps_the_area() -> None:
    sent = {
        "rooms": [
            {
                "name": "Adeline",
                "area": "adeline_s_room",
                "gate": "binary_sensor.door=off",
                "camera_entity": "camera.den",
            }
        ]
    }
    room = merge_options({}, sent)["rooms"][0]
    assert room["area"] == "adeline_s_room"
    assert room["name"] == "Adeline"


async def test_state_lists_areas(tmp_path: Path) -> None:
    path = tmp_path / "options.json"
    path.write_text(json.dumps(SAVED))
    areas = [{"id": "den", "name": "Den", "entities": ["camera.den"]}]

    async def read_states() -> list[dict[str, Any]]:
        return STATES

    async def read_areas() -> list[dict[str, Any]]:
        return areas

    async def broken() -> list[dict[str, Any]]:
        raise RuntimeError("no template")

    async def noop(*_: Any) -> None:
        return None

    for reader, expected in ((read_areas, areas), (broken, [])):
        app = create_app(
            SetupDeps(path, read_states, noop, noop, ("127.0.0.1",), reader)
        )
        client: TestClient[Any, Any] = TestClient(TestServer(app))
        await client.start_server()
        try:
            state = await (await client.get("/api/state")).json()
            assert state["areas"] == expected
            assert state["cameras"]  # pickers still load without areas
        finally:
            await client.close()
