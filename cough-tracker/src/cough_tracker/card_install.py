"""Register the cough graph card as a dashboard resource when the app starts.

The card is stored inline (a ``data:`` URL resource), so the app needs no
access to Home Assistant's config folder and the card is never served
without login. On every start the app makes sure exactly one resource
loads the card, at this app's version:

* an inline resource that defines ``cough-graph-card`` (one the app made
  earlier, or one added by hand) is updated in place, keeping its id;
* any other resource that loads the card (``/local/.../cough-graph-card.js``
  copied by hand, extra inline copies) is removed, so it never loads twice;
* with none, a new one is created.

Dashboards in YAML resource mode can't be changed through the API: the app
logs how to add the resource by hand and carries on.
"""

from __future__ import annotations

import base64
from collections.abc import Awaitable, Callable
import logging
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from .ha import HomeAssistantError

_LOGGER = logging.getLogger(__name__)

CARD_TAG = "cough-graph-card"
DEFINE_MARK = f'customElements.define("{CARD_TAG}"'
#: Shipped in the image next to the package (see Dockerfile).
CARD_FILE = Path("/opt/cough-tracker/cough-graph-card.js")

WsCall = Callable[[dict[str, Any]], Awaitable[Any]]


def data_url(source: str) -> str:
    """Inline module URL for ``source``."""
    return "data:text/javascript;base64," + base64.b64encode(source.encode()).decode()


def decode_data_url(url: str) -> str | None:
    """Content of a ``data:`` URL, or None for any other URL."""
    if not url.startswith("data:"):
        return None
    meta, _, payload = url.partition(",")
    try:
        if meta.endswith(";base64"):
            return base64.b64decode(payload).decode("utf-8", "replace")
        return unquote(payload)
    except ValueError:
        return None


def loads_card(url: str) -> bool:
    """Whether a resource URL loads the cough graph card."""
    content = decode_data_url(url)
    if content is not None:
        return DEFINE_MARK in content
    return url.split("?", 1)[0].endswith(f"/{CARD_TAG}.js")


async def install_card(ws: WsCall, source: str) -> str:
    """Make one resource load ``source``; return what was done (for the log)."""
    try:
        resources = await ws({"type": "lovelace/resources"})
    except HomeAssistantError as err:
        return f"not registered ({err}); add it by hand, see DOCS"
    if not isinstance(resources, list):
        return "not registered (unexpected answer from Home Assistant)"
    wanted = data_url(source)
    cards = [r for r in resources if loads_card(str(r.get("url", "")))]
    inline = [r for r in cards if str(r.get("url", "")).startswith("data:")]
    keep = inline[0] if inline else None
    try:
        if keep is None:
            await ws(
                {
                    "type": "lovelace/resources/create",
                    "res_type": "module",
                    "url": wanted,
                }
            )
            action = "registered"
        elif keep.get("url") != wanted or keep.get("type") != "module":
            await ws(
                {
                    "type": "lovelace/resources/update",
                    "resource_id": keep["id"],
                    "res_type": "module",
                    "url": wanted,
                }
            )
            action = "updated"
        else:
            action = "already current"
        removed = 0
        for res in cards:
            if res is not keep:
                await ws(
                    {"type": "lovelace/resources/delete", "resource_id": res["id"]}
                )
                removed += 1
    except HomeAssistantError as err:
        return f"not registered ({err}); add it by hand, see DOCS"
    return action + (f", removed {removed} duplicate(s)" if removed else "")


def read_card(path: Path = CARD_FILE) -> str | None:
    """Read the card shipped in the image (None when running from source)."""
    try:
        return path.read_text()
    except OSError:
        return None
