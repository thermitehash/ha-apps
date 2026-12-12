from datetime import time

import pytest

from cough_tracker.config import (
    Condition,
    ConfigError,
    gate_open,
    parse_condition,
    parse_gate,
    parse_options,
    parse_room,
)

GATE = [
    "binary_sensor.room_door=off",
    "cover.room_shade=closed",
    "media_player.sound_machine=playing",
]


def test_parse_condition_forms() -> None:
    assert parse_condition("cover.shade=closed") == Condition("cover.shade", "closed")
    assert parse_condition("media_player.x != off") == Condition(
        "media_player.x", "off", negate=True
    )
    for bad in ("cover.shade", "shade=closed", "cover.shade=", "Cover.X=on"):
        with pytest.raises(ConfigError):
            parse_condition(bad)


def test_gate_needs_every_condition_and_fails_closed() -> None:
    conds = tuple(parse_condition(c) for c in GATE)
    ok = {
        "binary_sensor.room_door": "off",
        "cover.room_shade": "closed",
        "media_player.sound_machine": "playing",
    }
    assert gate_open(conds, ok)
    assert not gate_open(conds, {**ok, "binary_sensor.room_door": "on"})
    assert not gate_open(conds, {**ok, "cover.room_shade": "opening"})
    assert not gate_open(conds, {**ok, "media_player.sound_machine": "idle"})
    missing = dict(ok)
    del missing["cover.room_shade"]
    assert not gate_open(conds, missing)
    # A negated condition still fails closed on unavailable.
    neg = (parse_condition("media_player.x!=off"),)
    assert gate_open(neg, {"media_player.x": "playing"})
    assert not gate_open(neg, {"media_player.x": "unavailable"})
    assert not gate_open((), ok)


def room(**extra: object) -> dict[str, object]:
    return {
        "name": "Kid's Room",
        "camera_entity": "camera.room",
        "gate": ", ".join(GATE),
        **extra,
    }


def test_parse_gate_separators() -> None:
    assert len(parse_gate("a.b=on, c.d=off\ne.f!=idle and g.h=x")) == 4
    assert parse_gate("  ") == ()


def test_parse_options_rooms() -> None:
    opts = parse_options({"rooms": [room(), room(name="Second", cough_threshold=0.5)]})
    first, second = opts.rooms
    assert first.slug == "kid_s_room" and first.cough_threshold == 0.25
    assert second.slug == "second" and second.cough_threshold == 0.5
    assert first.gate_entities == sorted(c.split("=")[0] for c in GATE)
    assert opts.pause_grace_s == 600 and opts.night_starts == time(16, 0)
    # A disabled room is skipped entirely.
    opts = parse_options({"rooms": [room(), room(name="Off", enabled=False)]})
    assert [r.slug for r in opts.rooms] == ["kid_s_room"]


def test_parse_options_errors() -> None:
    with pytest.raises(ConfigError, match="Add a room"):
        parse_options({"rooms": []})
    with pytest.raises(ConfigError, match="Add a room"):
        parse_options({"rooms": [room(enabled=False)]})
    with pytest.raises(ConfigError, match="at least one gate"):
        parse_options({"rooms": [room(gate="")]})
    with pytest.raises(ConfigError, match="camera_entity, stream_url"):
        parse_options({"rooms": [room(camera_entity="")]})
    with pytest.raises(ConfigError, match="rtsp"):
        parse_options({"rooms": [room(stream_url="http://x/y")]})
    with pytest.raises(ConfigError, match="same name"):
        parse_options({"rooms": [room(), room(name="kid-s room")]})
    with pytest.raises(ConfigError, match="needs a name"):
        parse_options({"rooms": [room(name=" ")]})
    with pytest.raises(ConfigError, match="HH:MM"):
        parse_options({"rooms": [room()], "night_starts": "7pm"})
    with pytest.raises(ConfigError, match="between"):
        parse_options({"rooms": [room(cough_threshold=0.99)]})
    opts = parse_options({"rooms": [room(stream_url="rtsps://h:7441/abc")]})
    assert "abc" not in repr(opts)


def test_keep_listening_is_optional_and_read_too() -> None:
    raw = {
        "name": "Room",
        "gate": "binary_sensor.door=off, media_player.hatch=playing",
        "camera_entity": "camera.room",
    }
    assert parse_room(raw, 0.25).keep_listening == ()
    room = parse_room({**raw, "keep_listening": "binary_sensor.door=off"}, 0.25)
    assert [str(c) for c in room.keep_listening] == ["binary_sensor.door=off"]
    assert room.gate_entities == ["binary_sensor.door", "media_player.hatch"]
    with pytest.raises(ConfigError):
        parse_room({**raw, "keep_listening": "door closed"}, 0.25)


def test_microphone_room() -> None:
    raw = {"name": "Room", "gate": "binary_sensor.door=off"}
    room = parse_room(
        {**raw, "microphone": "switch.room_mic_cough_tracker_stream"}, 0.25
    )
    assert room.microphone == "switch.room_mic_cough_tracker_stream"
    assert room.camera_entity == "" and room.stream_url == ""
    with pytest.raises(ConfigError, match="not both"):
        parse_room({**raw, "microphone": "switch.m", "camera_entity": "camera.c"}, 0.25)
    with pytest.raises(ConfigError, match="stream switch"):
        parse_room({**raw, "microphone": "media_player.m"}, 0.25)


def test_room_area() -> None:
    raw = {"name": "Adeline", "camera_entity": "camera.c", "gate": "switch.s=on"}
    assert parse_room(raw, 0.25).area == ""
    room = parse_room({**raw, "area": "adeline_s_room"}, 0.25)
    assert room.area == "adeline_s_room"
    assert room.slug == "adeline"  # the area never renames the sensors
    with pytest.raises(ConfigError):
        parse_room({**raw, "area": "Adeline's Room"}, 0.25)
