"""App options, the gate conditions and the MQTT broker settings."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import time
import json
import logging
from pathlib import Path
import re
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

OPTIONS_PATH = Path("/data/options.json")
SUPERVISOR_MQTT_URL = "http://supervisor/services/mqtt"
LOG_LEVELS = ("debug", "info", "warning", "error")
_ENTITY_RE = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
_CAMERA_RE = re.compile(r"^camera\.[a-z0-9_]+$")
_SWITCH_RE = re.compile(r"^switch\.[a-z0-9_]+$")
_AREA_RE = re.compile(r"^[a-z0-9_]+$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
#: States that never satisfy a condition, whatever it asks for: the gate
#: fails closed when a sensor drops off.
UNKNOWN_STATES = frozenset({"unknown", "unavailable", ""})


class ConfigError(Exception):
    """The options are invalid; the message says which and why."""


@dataclass(frozen=True, slots=True)
class Condition:
    """One gate condition: ``entity = state`` or ``entity != state``."""

    entity_id: str
    state: str
    negate: bool = False

    def met(self, current: str | None) -> bool:
        """Whether ``current`` satisfies this condition (unknown never does)."""
        if current is None or current in UNKNOWN_STATES:
            return False
        return (current != self.state) if self.negate else (current == self.state)

    def __str__(self) -> str:
        """Option-style text."""
        return f"{self.entity_id}{'!=' if self.negate else '='}{self.state}"


def parse_condition(text: str) -> Condition:
    """Parse ``binary_sensor.door=off`` / ``media_player.x != off``."""
    negate = "!=" in text
    left, sep, right = text.partition("!=" if negate else "=")
    entity_id, state = left.strip(), right.strip()
    if not sep or not _ENTITY_RE.match(entity_id) or not state:
        raise ConfigError(
            f"Gate condition {text!r} must look like entity_id=state "
            "or entity_id!=state"
        )
    return Condition(entity_id, state, negate)


def gate_open(conditions: tuple[Condition, ...], states: Mapping[str, str]) -> bool:
    """Return True when every condition is met (an empty gate never opens)."""
    if not conditions:
        return False
    return all(c.met(states.get(c.entity_id)) for c in conditions)


def parse_gate(text: str) -> tuple[Condition, ...]:
    """Parse ``a.b=on, c.d=closed`` (commas, new lines or `` and ``)."""
    parts = re.split(r",|\n|\s+and\s+", text)
    return tuple(parse_condition(p) for p in (p.strip() for p in parts) if p)


def slugify(name: str) -> str:
    """Room name -> entity-id-safe slug (``Kid's Room`` -> ``kid_s_room``)."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _hhmm(name: str, value: object) -> time:
    match = _HHMM_RE.match(str(value))
    if not match:
        raise ConfigError(f"{name} must be HH:MM (24-hour), got {value!r}")
    return time(int(match.group(1)), int(match.group(2)))


def _threshold(value: object, where: str) -> float:
    threshold = float(value)  # type: ignore[arg-type]
    if not 0.05 <= threshold <= 0.95:
        raise ConfigError(f"{where}: cough_threshold must be between 0.05 and 0.95")
    return threshold


@dataclass(frozen=True, slots=True)
class Room:
    """One monitored room: a camera's audio and the gate that allows it."""

    name: str
    slug: str
    gate: tuple[Condition, ...]
    camera_entity: str = ""
    #: Once a session has started, it keeps listening while these hold,
    #: even if the gate stops holding (sound machine off in the morning).
    keep_listening: tuple[Condition, ...] = ()
    stream_url: str = field(default="", repr=False)
    #: An ESPHome microphone's "Cough Tracker stream" switch (no camera).
    microphone: str = ""
    cough_threshold: float = 0.25
    #: Home Assistant area the room is (its Cough Tracker device is put there).
    area: str = ""

    @property
    def gate_entities(self) -> list[str]:
        """Entities whose state the gate and keep-listening conditions read."""
        return sorted({c.entity_id for c in (*self.gate, *self.keep_listening)})


@dataclass(frozen=True, slots=True)
class Options:
    """Validated app options."""

    rooms: tuple[Room, ...]
    pause_grace_s: float = 600.0
    episode_gap_s: float = 30.0
    night_starts: time = time(16, 0)
    night_ends: time = time(4, 0)
    keep_days: int = 90
    log_level: str = "info"


def parse_room(raw: Mapping[str, Any], default_threshold: float) -> Room:
    """Validate one entry of ``rooms``."""
    name = str(raw.get("name") or "").strip()
    slug = slugify(name)
    if not slug:
        raise ConfigError("Every room needs a name")
    gate = parse_gate(str(raw.get("gate") or ""))
    if not gate:
        raise ConfigError(
            f"{name}: add at least one gate condition, e.g. "
            "media_player.sound_machine=playing; with none the room is never heard"
        )
    keep_listening = parse_gate(str(raw.get("keep_listening") or ""))
    camera = str(raw.get("camera_entity") or "").strip()
    stream_url = str(raw.get("stream_url") or "").strip()
    if camera and not _CAMERA_RE.match(camera):
        raise ConfigError(
            f"{name}: camera_entity must be a camera entity, got {camera!r}"
        )
    microphone = str(raw.get("microphone") or "").strip()
    if microphone and not _SWITCH_RE.match(microphone):
        raise ConfigError(
            f"{name}: microphone must be the device's Cough Tracker stream "
            f"switch, got {microphone!r}"
        )
    if microphone and (camera or stream_url):
        raise ConfigError(f"{name}: listen through a camera or a microphone, not both")
    if not (camera or stream_url or microphone):
        raise ConfigError(f"{name}: set camera_entity, stream_url (RTSP) or microphone")
    if stream_url and not stream_url.startswith(("rtsp://", "rtsps://")):
        raise ConfigError(f"{name}: stream_url must be an rtsp:// or rtsps:// URL")
    area = str(raw.get("area") or "").strip()
    if area and not _AREA_RE.match(area):
        raise ConfigError(
            f"{name}: area must be a Home Assistant area id, got {area!r}"
        )
    threshold = raw.get("cough_threshold")
    return Room(
        name=name,
        slug=slug,
        gate=gate,
        keep_listening=keep_listening,
        camera_entity=camera,
        stream_url=stream_url,
        microphone=microphone,
        area=area,
        cough_threshold=(
            default_threshold if threshold is None else _threshold(threshold, name)
        ),
    )


def parse_options(raw: Mapping[str, Any]) -> Options:
    """Validate the Supervisor's options.json."""
    default_threshold = _threshold(raw.get("cough_threshold", 0.25), "options")
    rooms_raw = raw.get("rooms") or []
    if not isinstance(rooms_raw, list):
        raise ConfigError("rooms must be a list")
    rooms = tuple(
        parse_room(r, default_threshold)
        for r in rooms_raw
        if isinstance(r, Mapping) and r.get("enabled", True)
    )
    if not rooms:
        raise ConfigError("Add a room (and leave it enabled) to start listening")
    slugs = [r.slug for r in rooms]
    if len(set(slugs)) != len(slugs):
        raise ConfigError("Two rooms have the same name")
    log_level = str(raw.get("log_level", "info"))
    if log_level not in LOG_LEVELS:
        raise ConfigError(f"log_level must be one of {', '.join(LOG_LEVELS)}")
    return Options(
        rooms=rooms,
        pause_grace_s=60.0 * int(raw.get("pause_grace_minutes", 10)),
        episode_gap_s=float(int(raw.get("episode_gap_seconds", 30))),
        night_starts=_hhmm("night_starts", raw.get("night_starts", "16:00")),
        night_ends=_hhmm("night_ends", raw.get("night_ends", "04:00")),
        keep_days=int(raw.get("keep_days", 90)),
        log_level=log_level,
    )


def load_options(path: Path = OPTIONS_PATH) -> Options:
    """Read and validate options.json."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        raise ConfigError(f"Can't read {path}: {err}") from err
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} is not a JSON object")
    return parse_options(raw)


@dataclass(frozen=True, slots=True)
class MqttSettings:
    """Broker connection settings."""

    host: str
    port: int = 1883
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    ssl: bool = False


def mqtt_from_env(env: Mapping[str, str]) -> MqttSettings | None:
    """Broker from COUGH_TRACKER_MQTT_* (development and tests)."""
    host = env.get("COUGH_TRACKER_MQTT_HOST")
    if not host:
        return None
    return MqttSettings(
        host=host,
        port=int(env.get("COUGH_TRACKER_MQTT_PORT", "1883")),
        username=env.get("COUGH_TRACKER_MQTT_USERNAME") or None,
        password=env.get("COUGH_TRACKER_MQTT_PASSWORD") or None,
    )


async def mqtt_from_supervisor(
    token: str, url: str = SUPERVISOR_MQTT_URL, wait_s: float = 10.0
) -> MqttSettings:
    """Ask the Supervisor for the broker it provides (``services: mqtt:need``)."""
    try:
        async with (
            aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=wait_s)
            ) as session,
            session.get(url, headers={"Authorization": f"Bearer {token}"}) as resp,
        ):
            body = await resp.json()
    except (aiohttp.ClientError, TimeoutError, ValueError) as err:
        raise ConfigError(
            f"Couldn't get MQTT settings from the Supervisor: {err}"
        ) from err
    data = body.get("data") if isinstance(body, dict) else None
    if not isinstance(data, dict) or not data.get("host"):
        raise ConfigError("No MQTT broker: install and start the Mosquitto broker app")
    return MqttSettings(
        host=str(data["host"]),
        port=int(data.get("port", 1883)),
        username=data.get("username") or None,
        password=data.get("password") or None,
        ssl=bool(data.get("ssl", False)),
    )
