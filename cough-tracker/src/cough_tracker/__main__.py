"""Entry point: read options, connect MQTT, run the tracker until stopped."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from importlib.metadata import PackageNotFoundError, version
import logging
import os
from pathlib import Path
import signal
from zoneinfo import ZoneInfo

import numpy as np
import numpy.typing as npt

from . import audio
from .app import AudioSource, Tracker
from .card_install import install_card, read_card
from .classifier import DEFAULT_MODEL, YamnetScorer
from .config import (
    ConfigError,
    Room,
    load_options,
    mqtt_from_env,
    mqtt_from_supervisor,
)
from .discovery import PREFIX, Topics, discovery_payload
from .ha import SUPERVISOR_CORE, HomeAssistant, HomeAssistantError
from .mic import MIC_PORT, MicServer, mic_windows
from .mqtt import MqttLink
from .sessions import Store
from .setup_page import INGRESS_PORT, SetupDeps, Supervisor, serve

_LOGGER = logging.getLogger(__name__)


def _version() -> str:
    try:
        return version("cough-tracker")
    except PackageNotFoundError:
        return "dev"


async def run() -> None:
    """Run until SIGTERM/SIGINT."""
    env = os.environ
    options_path = Path(env.get("COUGH_TRACKER_OPTIONS", "/data/options.json"))
    token = env.get("COUGH_TRACKER_HA_TOKEN") or env.get("SUPERVISOR_TOKEN")
    if not token:
        raise ConfigError("No SUPERVISOR_TOKEN: enable homeassistant_api")
    ha = HomeAssistant(token, env.get("COUGH_TRACKER_HA_URL", SUPERVISOR_CORE))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    # The setup page comes up first, so a room with a mistake can be fixed there.
    supervisor = Supervisor(env.get("SUPERVISOR_TOKEN", token))
    page = None
    if env.get("COUGH_TRACKER_SETUP_PAGE", "1") != "0":
        page = await serve(
            SetupDeps(
                options_path,
                ha.all_states,
                supervisor.set_options,
                supervisor.restart,
                read_areas=ha.areas,
            ),
            int(env.get("COUGH_TRACKER_SETUP_PORT", INGRESS_PORT)),
        )
    card = read_card(
        Path(env.get("COUGH_TRACKER_CARD", "/opt/cough-tracker/cough-graph-card.js"))
    )
    if card is not None and env.get("COUGH_TRACKER_INSTALL_CARD", "1") != "0":
        try:
            _LOGGER.info("Cough graph card: %s", await install_card(ha.ws, card))
        except HomeAssistantError as err:
            _LOGGER.warning("Cough graph card not registered: %s", err)
    try:
        await _track(env, options_path, ha, token, stop)
    finally:
        if page is not None:
            await page.cleanup()
        await ha.close()


async def _place_devices(
    ha: HomeAssistant, rooms: tuple[Room, ...], tries: int = 6, wait_s: float = 10.0
) -> None:
    """Put each room's Cough Tracker device (and its sensors) in the room's area.

    Discovery creates the device a moment after MQTT connects, so a device that
    isn't registered yet is tried again a few times.
    """
    pending = [r for r in rooms if r.area]
    for _ in range(tries):
        waiting = []
        for room in pending:
            try:
                moved = await ha.place_device(f"{PREFIX}_{room.slug}", room.area)
            except HomeAssistantError as err:
                _LOGGER.warning("%s: couldn't set the area: %s", room.name, err)
                continue
            if moved is None:
                waiting.append(room)
            elif moved:
                _LOGGER.info("%s: device placed in area %s", room.name, room.area)
        pending = waiting
        if not pending:
            return
        await asyncio.sleep(wait_s)
    for room in pending:
        _LOGGER.warning("%s: device not found, area not set", room.name)


async def _start_mics(
    env: os._Environ[str], rooms: tuple[Room, ...], ha: HomeAssistant
) -> MicServer | None:
    """Open the UDP port when a room listens through an ESPHome microphone."""
    if not any(room.microphone for room in rooms):
        return None
    mics = MicServer(ha.set_switch)
    await mics.start(int(env.get("COUGH_TRACKER_MIC_PORT", MIC_PORT)))
    for room in rooms:
        if room.microphone:  # nothing streams until a room listens
            try:
                await ha.set_switch(room.microphone, False)
            except HomeAssistantError as err:
                _LOGGER.warning("%s: %s", room.name, err)
    return mics


async def _track(
    env: os._Environ[str],
    options_path: Path,
    ha: HomeAssistant,
    token: str,
    stop: asyncio.Event,
) -> None:
    """Listen in every configured room until ``stop``."""
    try:
        options = load_options(options_path)
    except ConfigError as err:
        _LOGGER.error("%s. Open Cough Tracker in the sidebar to fix it.", err)
        await stop.wait()
        return
    logging.getLogger().setLevel(options.log_level.upper())
    try:
        tz = ZoneInfo(await ha.time_zone())
    except HomeAssistantError as err:
        _LOGGER.warning("Using UTC: %s", err)
        tz = ZoneInfo("UTC")
    mqtt_settings = mqtt_from_env(env) or await mqtt_from_supervisor(token)
    app_version = _version()
    # One model shared by every room; YamnetScorer serialises calls.
    scorer = YamnetScorer(Path(env.get("COUGH_TRACKER_MODEL", str(DEFAULT_MODEL))))
    state_dir = Path(env.get("COUGH_TRACKER_STATE_DIR", "/data"))

    async def on_connect() -> None:
        for room in options.rooms:
            await link.publish(
                Topics(room.slug).discovery,
                discovery_payload(app_version, room.slug, room.name),
            )

    link = MqttLink(mqtt_settings, on_connect)
    mics = await _start_mics(env, options.rooms, ha)

    def make_tracker(room: Room) -> Tracker:
        async def read_gate() -> dict[str, str]:
            return await ha.states(room.gate_entities)

        async def open_audio() -> AudioSource:
            if room.microphone and mics is not None:
                server = mics

                def mic_source() -> AsyncIterator[npt.NDArray[np.float32]]:
                    return mic_windows(server, room.name, room.microphone)

                return mic_source
            if room.stream_url:
                args = audio.ffmpeg_args(room.stream_url)
            else:
                args = audio.ffmpeg_args(
                    await ha.hls_url(room.camera_entity), ha.auth_header
                )

            def source() -> AsyncIterator[npt.NDArray[np.float32]]:
                return audio.windows(args)

            return source

        store = Store(state_dir / f"sessions_{room.slug}.json", options.keep_days)
        store.recover()
        return Tracker(
            options,
            room,
            store,
            tz,
            read_gate=read_gate,
            open_audio=open_audio,
            scorer=scorer,
            publisher=link,
        )

    trackers = [make_tracker(room) for room in options.rooms]
    for tracker in trackers:
        link.on_command(tracker.topics.detection_set, tracker.set_detection)
    link.start()
    placing = asyncio.create_task(_place_devices(ha, options.rooms))
    for room in options.rooms:
        _LOGGER.info(
            "Cough Tracker %s, %s: starts when %s; keeps listening while %s;"
            " audio from %s; threshold %.2f",
            app_version,
            room.name,
            " and ".join(str(c) for c in room.gate),
            " and ".join(str(c) for c in room.keep_listening) or "they hold",
            room.microphone
            or ("stream URL" if room.stream_url else room.camera_entity),
            room.cough_threshold,
        )
    try:
        await asyncio.gather(*(t.run(stop) for t in trackers))
    finally:
        placing.cancel()
        if mics is not None:
            mics.close()
        await link.stop()


def main() -> None:
    """Console entry."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    try:
        asyncio.run(run())
    except ConfigError as err:
        _LOGGER.error("%s", err)
        raise SystemExit(1) from err


if __name__ == "__main__":
    main()
