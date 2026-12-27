"""The latest call as one: its first page, with what its repeats add."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any

from .calls import KINDS, is_medical
from .store import Call

# What a repeat may fill in when the first page left it blank.
_FILLS = ("business", "cross_streets", "nature", "age", "severity", "alarm_type")
_PLACE = ("address", "address_sure", "maps_url", "latitude", "longitude")


def local(paged_at: str) -> datetime:
    """Return a page's time with this house's time zone."""
    return datetime.fromisoformat(paged_at).astimezone()


@dataclass(frozen=True)
class Current:
    """A call and its repeat pages, oldest first."""

    call: Call
    repeats: tuple[Call, ...]

    @property
    def started(self) -> datetime:
        """The time of the first page. A repeat never moves it later."""
        return min(local(c.paged_at) for c in (self.call, *self.repeats))

    def recent(self, minutes: int, now: datetime) -> bool:
        """Whether the first page came within the last ``minutes``."""
        return now - self.started < timedelta(minutes=minutes)

    def merged(self) -> Call:
        """Fill the call's gaps from its repeats; corrections always win."""
        call = replace(self.call)
        for page in self.repeats:
            if call.kind == "unknown" and "kind" not in call.corrected:
                call.kind = page.kind
            for name in _FILLS:
                if not getattr(call, name) and name not in call.corrected:
                    setattr(call, name, getattr(page, name))
            better = page.address and (page.address_sure or not call.address)
            by_hand = {"address", "point"} & call.corrected.keys()
            if better and not call.address_sure and not by_hand:
                for name in _PLACE:
                    setattr(call, name, getattr(page, name))
        return call

    def view(self, *, patient: bool) -> dict[str, Any]:
        """Return what the dashboard card shows.

        Without ``patient``, a medical call's complaint and age and every
        call's details stay in the app.
        """
        call = self.merged()
        medical = is_medical(call.kind)
        title = call.title or KINDS[call.kind][0]
        if medical and not patient:
            title = "Medical call"
        pages = sorted((self.call, *self.repeats), key=lambda c: c.paged_at)
        details: list[str] = []
        for page in pages if patient else ():
            if page.details and page.details not in details:
                details.append(page.details)
        return {
            "title": title,
            "level": call.severity if medical else call.alarm_type,
            "started": self.started.isoformat(),
            "repeats": [local(c.paged_at).isoformat() for c in pages[1:]],
            "business": call.business,
            "address": call.address,
            "address_sure": call.address_sure or "point" in call.corrected,
            "cross_streets": call.cross_streets,
            "mutual_aid": call.mutual_aid,
            "aid_to": call.aid_to,
            "maps_url": call.maps_url,
            "latitude": call.latitude,
            "longitude": call.longitude,
            "details": details,
            "failed": call.status == "failed",
        }


def current_call(calls: Iterable[Call]) -> Current | None:
    """Return the call whose first page is the newest.

    A page still being worked on doesn't count yet: it may turn out to repeat
    the call that is showing.
    """
    ready = [call for call in calls if call.status != "working"]
    mains = {call.key: call for call in ready if not call.repeat_of}
    found = [
        Current(
            call,
            tuple(
                sorted(
                    (c for c in ready if c.repeat_of == key), key=lambda c: c.paged_at
                )
            ),
        )
        for key, call in mains.items()
    ]
    return max(found, key=lambda c: c.started, default=None)
