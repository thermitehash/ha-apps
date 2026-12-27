"""Where page audio comes from.

A source turns something (a shared link today, a radio receiver later) into a
:class:`PageAudio`. Everything after that, in ``pipeline.py``, is the same for
every source.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time as clock, timedelta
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

# FireTextResponse's own History list: a heading per day, then two rows a page.
_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]
_HISTORY = re.compile(
    rf"^[ \t]*(?P<month>{'|'.join(_MONTHS)})[ \t]+(?P<day>\d{{1,2}})[ \t]*$"
    r"|PAGE[ \t]+(?P<row>CALL|AUDIO)[ \t]*#[ \t]*(?P<number>\d{1,3})(?!\d)"
    r"(?:\s+(?P<time>\d{2}:\d{2}:\d{2})(?![\d:]))?",
    re.I | re.M,
)
# The audio alert follows its call within a minute or so.
AUDIO_WITHIN = timedelta(minutes=5)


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
    # Read from the History list, so it may be hours or days old.
    listed: bool = False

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


def looks_like_history(text: str) -> bool:
    """Whether a screenshot shows FireTextResponse's History list."""
    return any(m["row"] for m in _HISTORY.finditer(text))


def _latest(month: str, day: int, today: date) -> date | None:
    """Return the last time this day came around; the list shows no year."""
    for year in (today.year, today.year - 1):
        try:
            found = date(year, _MONTHS.index(month.capitalize()) + 1, day)
        except ValueError:
            continue
        if found <= today:
            return found
    return None


def parse_history(
    texts: Iterable[str], folder: str, today: date
) -> tuple[list[FtrPage], list[str]]:
    """Read the pages in a History list, oldest first, and name the unusable ones.

    ``texts`` are several readings of one picture. The PAGE CALL time is the
    time in the recording's name; the PAGE AUDIO time is when the alert went
    out. A misread digit must not fetch some other name, so all readings must
    agree, and the audio row must fit its call when it's in the picture.
    """
    if not folder:
        raise SourceError("Set your department folder in the app's Configuration tab.")
    readings = {reading for text in texts for reading in _rows(text, today)}
    dates = defaultdict(set)  # one row can't be on two days
    for day, row, number, time in readings:
        if day and time:
            dates[row, number, time].add(day)
    # (day, number) -> row -> the times read for it.
    found: dict[tuple[date, int], dict[str, set[datetime]]] = defaultdict(
        lambda: defaultdict(set)
    )
    undated = set()
    for day, row, number, time in readings:
        if day is None:
            if (row, number, time) not in dates:
                undated.add(number)
            continue
        times = found[day, number][row]
        if time and len(dates[row, number, time]) == 1:
            times.add(datetime.combine(day, time))
    pages, unread = [], []
    for (day, number), rows in sorted(found.items(), reverse=True):
        calls, audios = rows.get("CALL", set()), rows.get("AUDIO")
        if not calls and audios:
            # Paged just before midnight, with the audio alert just after it.
            before = found.get((day - timedelta(days=1), number), {})
            if any(_fits(c, a) for c in before.get("CALL", ()) for a in audios):
                continue
        call = next(iter(calls)) if len(calls) == 1 else None
        fits = audios is None or (audios and all(_fits(call, a) for a in audios))
        if call and fits:
            stamp = call.strftime(STAMP_FORMAT)
            pages.append(FtrPage(folder, stamp, number, listed=True))
        else:
            unread.append(f"page {number} on {day:%b} {day.day}")
    # A reading that missed the date doesn't matter if another one got the row.
    undated -= {number for _, number in found}
    unread += [f"page {number} (no clear date)" for number in sorted(undated)]
    return sorted(pages, key=lambda page: page.paged_at), unread


def _rows(
    text: str, today: date
) -> Iterator[tuple[date | None, str, int, clock | None]]:
    """Yield each row of one reading: its day, CALL or AUDIO, number and time.

    The list runs newest first, so a number that goes up means a date heading
    was missed. The rows after it have no known day.
    """
    day: date | None = None
    last = (1000, 0)
    for m in _HISTORY.finditer(text):
        if m["month"]:
            day, last = _latest(m["month"], int(m["day"]), today), (1000, 0)
            continue
        row, number = m["row"].upper(), int(m["number"])
        place = (number, int(row == "AUDIO"))
        if place >= last:
            day = None
        last = place
        try:
            time = clock.fromisoformat(m["time"]) if m["time"] else None
        except ValueError:
            time = None
        yield day, row, number, time


def _fits(call: datetime | None, audio: datetime) -> bool:
    return call is not None and timedelta(0) <= audio - call <= AUDIO_WITHIN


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
