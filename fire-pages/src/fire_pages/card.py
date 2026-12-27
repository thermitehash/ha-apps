"""Adds the dashboard card to Home Assistant's dashboard resources.

The card is stored inline (a ``data:`` address), so the app needs no access to
Home Assistant's config folder. At each start exactly one resource loads the
card, at this app's version. Nothing is put on a dashboard.
"""

from __future__ import annotations

import base64
import logging
from pathlib import Path
from typing import Any

import aiohttp

from .ha import HomeAssistant, HomeAssistantError

_LOGGER = logging.getLogger(__name__)
CARD_FILE = Path(__file__).parent / "static" / "fire-pages-card.js"
SELF_INFO = "http://supervisor/addons/self/info"
_PREFIX = "data:text/javascript;base64,"
_MARK = 'customElements.define("fire-pages-card"'


async def own_slug(token: str, url: str = SELF_INFO) -> str:
    """Ask the Supervisor for this app's slug; "" when it can't say."""
    try:
        async with (
            aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session,
            session.get(url, headers={"Authorization": f"Bearer {token}"}) as resp,
        ):
            return str((await resp.json())["data"]["slug"])
    except aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError:
        return ""


def card_url(slug: str, version: str) -> str:
    """Return the card as an address that holds its whole code."""
    code = CARD_FILE.read_text(encoding="utf-8")
    code = code.replace("__SLUG__", slug).replace("__VERSION__", version)
    return _PREFIX + base64.b64encode(code.encode()).decode()


def _is_card(resource: dict[str, Any]) -> bool:
    url = str(resource.get("url", ""))
    if not url.startswith(_PREFIX):
        return False
    try:
        return _MARK.encode() in base64.b64decode(url.removeprefix(_PREFIX))
    except ValueError:
        return False


async def install_card(ha: HomeAssistant, slug: str, version: str) -> bool:
    """Make one resource load this version of the card."""
    url = card_url(slug, version)
    try:
        async with ha.connect() as conn:
            resources = await conn.command("lovelace/resources")
            mine = [r for r in resources or [] if _is_card(r)]
            body = {"res_type": "module", "url": url}
            if not mine:
                await conn.command("lovelace/resources/create", **body)
            elif mine[0]["url"] != url:
                await conn.command(
                    "lovelace/resources/update", resource_id=mine[0]["id"], **body
                )
            for extra in mine[1:]:
                await conn.command("lovelace/resources/delete", resource_id=extra["id"])
    except HomeAssistantError as err:
        _LOGGER.warning("The dashboard card couldn't be added: %s", err)
        return False
    _LOGGER.info("The dashboard card is ready to add")
    return True
