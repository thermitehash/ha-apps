"""Where page audio comes from.

A source turns something (a shared link today, a radio receiver later) into a
:class:`PageAudio`. Everything after that, in ``pipeline.py``, is the same for
every source.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import re
from typing import Protocol

import aiohttp

FTR_HOST = "http://ftrpage.com"
MAX_AUDIO = 10 * 1024 * 1024
STAMP_FORMAT = "%m%d%Y%H%M%S"

_STAMP_IN_HEADING = re.compile(r"PAGE\s+(?:AUDIO|CALL)\s*!?\s*(\d{14})(?!\d)", re.I)
# The day's page count, only where the alert puts it: other notifications in a
# screenshot can hold a "#12" of their own.
_PAGE_NUMBER = re.compile(
    r"(?:PAGE\s*#|\.mp3\s*#|PAGE\s+(?:AUDIO|CALL)\s*!?\s*\d{14}\s*#)\s*(\d{1,3})(?!\d)",
    re.I,
)
_LINK = re.compile(
    r"ftrpage\.com/([a-z]{3}\d{1,6}[a-z]?)/FTR(\d{1,6})PAGEAUDIO(\d{14})\.mp3", re.I
)


class SourceError(Exception):
    """The page can't be used; the message is shown to the user."""


@dataclass(frozen=True)
class PageAudio:
    """One recording, whatever it came from."""

    key: str
    paged_at: datetime
    source: str
    audio: bytes


class AudioSource(Protocol):
    """Fetches the audio for one page."""

    name: str

    async def fetch(self) -> PageAudio:
        """Return the recording, or raise :class:`SourceError`."""


@dataclass(frozen=True)
class FtrPage:
    """A FireTextResponse recording: the department folder and local time."""

    folder: str
    stamp: str
    # The department's page count that day; 0 when the alert didn't show it.
    number: int = 0

    @property
    def paged_at(self) -> datetime:
        """The local time in the file name."""
        return datetime.strptime(self.stamp, STAMP_FORMAT)

    @property
    def url(self) -> str:
        """The recording's address."""
        number = re.sub(r"\D", "", self.folder)
        return f"{FTR_HOST}/{self.folder}/FTR{number}%20PAGE%20AUDIO%20{self.stamp}.mp3"


def looks_like_page(text: str) -> bool:
    """Whether shared text is a FireTextResponse page at all."""
    return "ftrpage" in text.lower() or bool(_STAMP_IN_HEADING.search(text))


def page_number(text: str) -> int:
    """Return the day's page count, or 0 when it's absent or read two ways."""
    numbers = {int(m[1]) for m in _PAGE_NUMBER.finditer(text)}
    return numbers.pop() if len(numbers) == 1 else 0


def parse_ftr(text: str, folder: str) -> FtrPage:
    """Read a page out of a link, notification text or a screenshot's text.

    Notifications wrap the link over several lines, so white space inside it is
    ignored. When the text shows the time twice (heading and link), both must
    agree: a misread digit must not fetch some other name.
    """
    if not folder:
        raise SourceError("Set your department folder in the app's Configuration tab.")
    squeezed = re.sub(r"(?:\s|%20|\+)+", "", text)
    links = {(m[1].lower(), m[2], m[3]) for m in _LINK.finditer(squeezed)}
    headings = {m[1] for m in _STAMP_IN_HEADING.finditer(text)}
    if len(links) > 1:
        raise SourceError("That holds more than one page. Send one at a time.")
    if links:
        found, number, stamp = links.pop()
        if found != folder or number != re.sub(r"\D", "", folder):
            raise SourceError("That link isn't from your department's folder.")
        if headings and stamp not in headings:
            raise SourceError(
                "The time in the link and in the heading don't match. "
                "Paste the link instead."
            )
    elif len(headings) == 1:
        stamp = headings.pop()
    elif headings:
        raise SourceError("That holds more than one page. Send one at a time.")
    else:
        raise SourceError("No page recording link found in that.")
    page = FtrPage(folder, stamp, page_number(text))
    try:
        _ = page.paged_at
    except ValueError as err:
        raise SourceError("The time in that link isn't a real time.") from err
    return page


class FtrLinkSource:
    """Downloads exactly the recording that was shared. Never tries others."""

    name = "FireTextResponse"

    def __init__(
        self, page: FtrPage, *, url: str | None = None, waits: tuple[float, ...] = ()
    ) -> None:
        """Set ``waits``, the pauses before asking again during an upload."""
        self.page = page
        self._url = url or page.url
        self._waits = waits

    async def fetch(self) -> PageAudio:
        """Download the recording."""
        for wait in (*self._waits, None):
            audio = await self._get()
            if audio is not None:
                return PageAudio(self.page.stamp, self.page.paged_at, self.name, audio)
            if wait is not None:
                await asyncio.sleep(wait)
        raise SourceError("The recording isn't on the server.")

    async def _get(self) -> bytes | None:
        timeout = aiohttp.ClientTimeout(total=30)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(self._url, allow_redirects=False) as resp,
            ):
                if resp.status == 404:
                    return None
                if resp.status != 200 or not resp.content_type.startswith("audio/"):
                    raise SourceError(
                        f"The server didn't return a recording (HTTP {resp.status})."
                    )
                audio = bytearray()
                async for chunk in resp.content.iter_chunked(65536):
                    audio += chunk
                    if len(audio) > MAX_AUDIO:
                        raise SourceError("That recording is too large.")
                return bytes(audio)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise SourceError("Couldn't reach the recording's server.") from err
