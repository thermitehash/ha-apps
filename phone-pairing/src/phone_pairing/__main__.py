"""Entry point: read options, serve the ingress page until stopped."""

from __future__ import annotations

import asyncio
from importlib.metadata import PackageNotFoundError, version
import json
import logging
import os
from pathlib import Path
import signal

from . import service
from .autoadd import AutoAdd
from .ha import SUPERVISOR_WS, HomeAssistant, HomeAssistantError
from .web import INGRESS_PROXY, PairingWeb

_LOGGER = logging.getLogger(__name__)
OPTIONS = Path("/data/options.json")
PORT = 8099


def _version() -> str:
    try:
        return version("phone-pairing")
    except PackageNotFoundError:
        return "dev"


def _options() -> dict[str, object]:
    if OPTIONS.is_file():
        try:
            data = json.loads(OPTIONS.read_text())
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}
    return {}


async def migrate(ha: HomeAssistant) -> None:
    """Move watches, work phones and iPads out of home/away; log each change."""
    try:
        async with ha.connect() as conn:
            changes = await service.migrate(conn)
    except (HomeAssistantError, service.PairingError) as err:
        _LOGGER.warning("Couldn't check device links at start: %s", err)
        return
    for change in changes:
        _LOGGER.info("Device links: %s", change)


async def run() -> None:
    """Serve until SIGTERM/SIGINT."""
    env = os.environ
    token = env.get("PHONE_PAIRING_HA_TOKEN") or env.get("SUPERVISOR_TOKEN")
    if not token:
        raise SystemExit("No SUPERVISOR_TOKEN: enable homeassistant_api")
    url = env.get("PHONE_PAIRING_HA_WS", SUPERVISOR_WS)
    allow = frozenset(
        filter(None, env.get("PHONE_PAIRING_ALLOW", INGRESS_PROXY).split(","))
    )
    ha = HomeAssistant(url, token)
    page = PairingWeb(ha, _version(), allow=allow)
    await migrate(ha)
    auto = AutoAdd(ha) if _options().get("auto_add", True) else None
    if auto is not None:
        auto.start()
    await page.start("0.0.0.0", int(env.get("PHONE_PAIRING_PORT", PORT)))
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    if auto is not None:
        await auto.stop()
    await page.stop()


def main() -> None:
    """Configure logging from the app options and run."""
    level = str(_options().get("log_level", "info"))
    logging.basicConfig(
        level=level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    asyncio.run(run())


if __name__ == "__main__":
    main()
