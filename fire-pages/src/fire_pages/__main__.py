"""Entry point: read options, listen for shares, serve the page until stopped."""

from __future__ import annotations

import asyncio
from importlib.metadata import PackageNotFoundError, version
import json
import logging
import os
from pathlib import Path
import signal
from typing import Any

from .card import install_card, own_slug
from .ha import SUPERVISOR_WS, HomeAssistant
from .listener import Listener
from .pipeline import Pipeline, Settings
from .rules import RuleBook
from .sensors import Sensors, find_broker
from .store import Store
from .web import INGRESS_PROXY, PagesWeb

_LOGGER = logging.getLogger(__name__)
PORT = 8099


def _version() -> str:
    try:
        return version("fire-pages")
    except PackageNotFoundError:
        return "dev"


def _options(data: Path) -> dict[str, Any]:
    try:
        options = json.loads((data / "options.json").read_text())
    except OSError, ValueError:
        return {}
    return options if isinstance(options, dict) else {}


def settings_from(options: dict[str, Any]) -> Settings:
    """App options -> pipeline settings."""
    return Settings(
        department=str(options.get("department") or "").strip().lower(),
        area=str(options.get("area") or "").strip(),
        speech_entity=str(options.get("speech_entity") or ""),
        ai_entity=str(options.get("ai_entity") or ""),
        listen_entity=str(options.get("listen_entity") or ""),
        notify=tuple(options.get("notify") or ()),
        departments=tuple(
            name.strip() for name in options.get("departments") or () if name.strip()
        ),
        look_up_addresses=options.get("look_up_addresses") is not False,
    )


async def hourly(pipeline: Pipeline) -> None:
    """Delete recordings on time and keep the list of nearby roads fresh."""
    while True:
        try:
            pipeline.prune()
        except OSError:
            _LOGGER.exception("Couldn't delete old recordings")
        await pipeline.refresh_roads()
        await asyncio.sleep(3600)


async def add_to_dashboards(ha: HomeAssistant, token: str) -> None:
    """Offer the card in the dashboard editor, once Home Assistant answers."""
    slug = await own_slug(token)
    for wait in (0, 30, 120, 600) if slug else ():
        await asyncio.sleep(wait)
        if await install_card(ha, slug, _version()):
            return


async def run(data: Path, options: dict[str, Any]) -> None:
    """Serve until SIGTERM/SIGINT."""
    env = os.environ
    token = env.get("FIRE_PAGES_HA_TOKEN") or env.get("SUPERVISOR_TOKEN")
    if not token:
        raise SystemExit("No SUPERVISOR_TOKEN: enable homeassistant_api")
    ha = HomeAssistant(env.get("FIRE_PAGES_HA_WS", SUPERVISOR_WS), token)
    allow = frozenset(
        filter(None, env.get("FIRE_PAGES_ALLOW", INGRESS_PROXY).split(","))
    )
    pipeline = Pipeline(
        ha, Store(data / "calls"), settings_from(options), RuleBook(data / "rules.json")
    )
    pipeline.recover()
    pipeline.catch_up()
    page = PagesWeb(pipeline, _version(), allow=allow)
    listener = Listener(ha, page.submit_text)
    listener.start()
    upkeep = asyncio.create_task(hourly(pipeline))
    extras = asyncio.create_task(add_to_dashboards(ha, token))
    broker = await find_broker(token)
    sensors = Sensors(pipeline, broker, _version()) if broker else None
    if sensors is None:
        _LOGGER.info("No MQTT broker, so there are no sensors")
    else:
        sensors.start()
    await page.start("0.0.0.0", int(env.get("FIRE_PAGES_PORT", PORT)))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    upkeep.cancel()
    extras.cancel()
    if sensors is not None:
        await sensors.stop()
    await listener.stop()
    await pipeline.stop()
    await page.stop()


def main() -> None:
    """Configure logging from the app options and run."""
    data = Path(os.environ.get("FIRE_PAGES_DATA", "/data"))
    options = _options(data)
    logging.basicConfig(
        level=str(options.get("log_level", "info")).upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(run(data, options))


if __name__ == "__main__":
    main()
