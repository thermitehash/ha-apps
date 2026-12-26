"""Pages shared from the iPhone, received as Home Assistant events.

``mobile_app.share`` comes from the Home Assistant app in the share sheet.
``fire_pages_submit`` is for a Shortcut that reads a screenshot's text.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import Any

from .ha import HomeAssistant, HomeAssistantError
from .sources import SourceError, looks_like_page

_LOGGER = logging.getLogger(__name__)
EVENTS = ("mobile_app.share", "fire_pages_submit")


def shared_text(data: dict[str, Any]) -> str:
    """Join the text parts of a share."""
    parts = [data.get(k) for k in ("text", "url", "entered")]
    return "\n".join(p for p in parts if isinstance(p, str))


class Listener:
    """Keeps one subscription per event open, reconnecting when Core restarts."""

    def __init__(
        self, ha: HomeAssistant, submit: Callable[[str], Any], *, retry: float = 10
    ) -> None:
        """``submit`` gets the text of each shared page."""
        self._ha = ha
        self._submit = submit
        self._retry = retry
        self._tasks: list[asyncio.Task[None]] = []

    def start(self) -> None:
        """Begin listening."""
        self._tasks = [asyncio.create_task(self._listen(e)) for e in EVENTS]

    async def stop(self) -> None:
        """Stop listening."""
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _listen(self, event: str) -> None:
        while True:
            try:
                async with self._ha.connect() as conn:
                    async for data in conn.events(event):
                        self._handle(shared_text(data))
            except HomeAssistantError as err:
                _LOGGER.debug("%s: %s", event, err)
            await asyncio.sleep(self._retry)

    def _handle(self, text: str) -> None:
        if not looks_like_page(text):
            return
        try:
            self._submit(text)
        except SourceError as err:
            _LOGGER.warning("A shared page wasn't used: %s", err)
