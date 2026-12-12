"""Serve the setup page with sample rooms and entities for the smoke test.

Usage: python serve.py PORT OUT.json  (saved options are written to OUT.json)
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
import tempfile
from typing import Any

from aiohttp import web

from cough_tracker.setup_page import SetupDeps, create_app

OPTIONS = {
    "rooms": [
        {
            "name": "Nursery",
            "area": "nursery",
            "enabled": True,
            "camera_entity": "camera.nursery_high",
            "gate": "binary_sensor.nursery_door=off, cover.nursery_shade=closed, "
            "media_player.nursery_sound_machine=playing",
            "keep_listening": "binary_sensor.nursery_door=off",
        },
        {
            "name": "Kid's Room",
            "enabled": False,
            "stream_url": "rtsp://192.0.2.10:7447/sample",
            "gate": "binary_sensor.kids_door=off",
        },
        {
            "name": "Playroom",
            "area": "playroom",
            "enabled": True,
            "microphone": "switch.playroom_mic_cough_tracker_stream",
            "gate": "binary_sensor.hall_motion=off",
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


def _s(entity_id: str, state: str, name: str, **attrs: Any) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "state": state,
        "attributes": {"friendly_name": name, **attrs},
    }


STATES = [
    _s("camera.nursery_high", "streaming", "Nursery camera (high)"),
    _s("camera.nursery_low", "streaming", "Nursery camera (low)"),
    _s("camera.porch", "idle", "Porch camera"),
    _s("binary_sensor.nursery_door", "off", "Nursery door", device_class="door"),
    _s("binary_sensor.kids_door", "on", "Kid's room door", device_class="door"),
    _s("binary_sensor.hall_motion", "off", "Hall motion", device_class="motion"),
    _s("cover.nursery_shade", "closed", "Nursery shade"),
    _s(
        "switch.playroom_mic_cough_tracker_stream",
        "off",
        "Playroom Mic Cough Tracker stream",
    ),
    _s(
        "switch.den_voice_cough_tracker_stream", "off", "Den Voice Cough Tracker stream"
    ),
    _s("media_player.nursery_sound_machine", "idle", "Nursery sound machine"),
    _s("light.nursery_lamp", "off", "Nursery lamp"),
    _s(
        "input_select.house_mode",
        "Night",
        "House mode",
        options=["Day", "Evening", "Night"],
    ),
]


AREAS = [
    {
        "id": "nursery",
        "name": "Nursery",
        "entities": [
            "camera.nursery_high",
            "camera.nursery_low",
            "binary_sensor.nursery_door",
            "cover.nursery_shade",
            "media_player.nursery_sound_machine",
            "light.nursery_lamp",
        ],
    },
    {"id": "kids_room", "name": "Kid's Room", "entities": ["binary_sensor.kids_door"]},
    {
        "id": "playroom",
        "name": "Playroom",
        "entities": ["switch.playroom_mic_cough_tracker_stream"],
    },
    {
        "id": "den",
        "name": "Den",
        "entities": ["switch.den_voice_cough_tracker_stream"],
    },
    {"id": "hall", "name": "Hall", "entities": ["binary_sensor.hall_motion"]},
]


async def main(port: int, out: Path) -> None:
    """Serve until killed."""
    path = Path(tempfile.mkdtemp()) / "options.json"
    path.write_text(json.dumps(OPTIONS))

    async def read_states() -> list[dict[str, Any]]:
        return STATES

    async def read_areas() -> list[dict[str, Any]]:
        return AREAS

    async def write(options: dict[str, Any]) -> None:
        out.write_text(json.dumps(options))  # noqa: ASYNC240 (test helper)

    async def restart() -> None:
        return None

    runner = web.AppRunner(
        create_app(
            SetupDeps(
                path,
                read_states,
                write,
                restart,
                ("127.0.0.1",),
                read_areas=read_areas,
            )
        )
    )
    await runner.setup()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    print("ready", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]), Path(sys.argv[2])))
