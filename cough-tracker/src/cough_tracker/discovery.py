"""MQTT topics and Home Assistant device discovery (one device per room)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

PREFIX = "cough_tracker"
AVAILABILITY_TOPIC = f"{PREFIX}/status"
HA_STATUS_TOPIC = "homeassistant/status"


@dataclass(frozen=True, slots=True)
class Topics:
    """A room's MQTT topics."""

    slug: str

    @property
    def base(self) -> str:
        """Topic root for the room."""
        return f"{PREFIX}/{self.slug}"

    @property
    def state(self) -> str:
        """Live state JSON."""
        return f"{self.base}/state"

    @property
    def status_detail(self) -> str:
        """Stream error text."""
        return f"{self.base}/status_detail"

    @property
    def current(self) -> str:
        """Current session summary (attributes)."""
        return f"{self.base}/current"

    @property
    def last_night(self) -> str:
        """Last finished night."""
        return f"{self.base}/last_night"

    @property
    def last_nap(self) -> str:
        """Last finished nap."""
        return f"{self.base}/last_nap"

    @property
    def detection(self) -> str:
        """Cough detection switch state (ON/OFF)."""
        return f"{self.base}/detection"

    @property
    def detection_set(self) -> str:
        """Cough detection switch commands."""
        return f"{self.base}/detection/set"

    @property
    def discovery(self) -> str:
        """Device-discovery config topic."""
        return f"homeassistant/device/{PREFIX}_{self.slug}/config"


def discovery_payload(version: str, slug: str, room: str) -> dict[str, Any]:
    """Device-based discovery for one room's entities."""
    t = Topics(slug)
    uid = f"{PREFIX}_{slug}"

    def sensor(
        key: str, name: str, topic: str, template: str, icon: str, **extra: Any
    ) -> dict[str, Any]:
        return {
            "p": "sensor",
            "name": name,
            "unique_id": f"{uid}_{key}",
            "default_entity_id": f"sensor.{uid}_{key}",
            "state_topic": topic,
            "value_template": template,
            "icon": icon,
            **extra,
        }

    count = {"state_class": "measurement", "unit_of_measurement": "coughs"}
    minutes = {
        "device_class": "duration",
        "state_class": "measurement",
        "unit_of_measurement": "min",
    }
    rate = {"state_class": "measurement", "unit_of_measurement": "coughs/h"}
    return {
        "device": {
            "identifiers": [uid],
            "name": f"Cough Tracker {room}",
            "manufacturer": "thermitehash",
            "model": "Cough Tracker (YAMNet)",
            "sw_version": version,
        },
        "origin": {
            "name": "Cough Tracker",
            "sw_version": version,
            "support_url": "https://github.com/thermitehash/ha-apps",
        },
        "availability_topic": AVAILABILITY_TOPIC,
        "components": {
            "detection": {
                "p": "switch",
                "name": "Cough detection",
                "unique_id": f"{uid}_detection",
                "default_entity_id": f"switch.{uid}_detection",
                "state_topic": t.detection,
                "command_topic": t.detection_set,
                "payload_on": "ON",
                "payload_off": "OFF",
                "icon": "mdi:account-voice",
            },
            "listening": {
                "p": "binary_sensor",
                "name": "Listening",
                "unique_id": f"{uid}_listening",
                "default_entity_id": f"binary_sensor.{uid}_listening",
                "device_class": "running",
                "state_topic": t.state,
                "value_template": "{{ 'ON' if value_json.listening else 'OFF' }}",
                "icon": "mdi:ear-hearing",
            },
            "status": sensor(
                "status",
                "Status",
                t.state,
                "{{ value_json.status }}",
                "mdi:information-outline",
                device_class="enum",
                options=["idle", "listening", "paused", "stream_error"],
                json_attributes_topic=t.status_detail,
                entity_category="diagnostic",
            ),
            "coughs": sensor(
                "coughs",
                "Coughs this session",
                t.state,
                "{{ value_json.coughs }}",
                "mdi:account-voice",
                json_attributes_topic=t.current,
                **count,
            ),
            "coughs_last_hour": sensor(
                "coughs_last_hour",
                "Coughs last hour",
                t.state,
                "{{ value_json.coughs_last_hour }}",
                "mdi:timer-sand",
                **count,
            ),
            "episodes": sensor(
                "episodes",
                "Coughing episodes this session",
                t.state,
                "{{ value_json.episodes }}",
                "mdi:chart-bubble",
                state_class="measurement",
            ),
            "longest_quiet": sensor(
                "longest_quiet",
                "Longest quiet stretch this session",
                t.state,
                "{{ value_json.longest_quiet_minutes }}",
                "mdi:sleep",
                **minutes,
            ),
            "last_cough": sensor(
                "last_cough",
                "Last cough",
                t.state,
                "{{ value_json.last_cough or 'None' }}",
                "mdi:clock-outline",
                device_class="timestamp",
            ),
            "peak_score": sensor(
                "peak_score",
                "Peak cough score last minute",
                t.state,
                "{{ value_json.peak_score }}",
                "mdi:tune-vertical",
                state_class="measurement",
                entity_category="diagnostic",
            ),
            "last_night_coughs": sensor(
                "last_night_coughs",
                "Last night coughs",
                t.last_night,
                "{{ value_json.coughs }}",
                "mdi:weather-night",
                json_attributes_topic=t.last_night,
                **count,
            ),
            "last_night_coughs_per_hour": sensor(
                "last_night_coughs_per_hour",
                "Last night coughs per hour",
                t.last_night,
                "{{ value_json.coughs_per_hour }}",
                "mdi:chart-line",
                **rate,
            ),
            "last_night_episodes": sensor(
                "last_night_episodes",
                "Last night coughing episodes",
                t.last_night,
                "{{ value_json.episodes }}",
                "mdi:chart-bubble",
                state_class="measurement",
            ),
            "last_night_longest_quiet": sensor(
                "last_night_longest_quiet",
                "Last night longest quiet stretch",
                t.last_night,
                "{{ value_json.longest_quiet_minutes }}",
                "mdi:sleep",
                **minutes,
            ),
            "last_nap_coughs": sensor(
                "last_nap_coughs",
                "Last nap coughs",
                t.last_nap,
                "{{ value_json.coughs }}",
                "mdi:weather-sunset",
                json_attributes_topic=t.last_nap,
                **count,
            ),
        },
    }
