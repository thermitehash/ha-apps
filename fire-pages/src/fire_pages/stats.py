"""Quick numbers for the top of the page, from the calls saved here."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from .calls import FIRST_ALARM, is_medical
from .current import current_call, local
from .store import Call

WEEK = timedelta(days=7)
# How many weeks before this one say what is usual, and the fewest that can.
MOST_WEEKS, FEWEST_WEEKS = 12, 4


def _last_call(calls: Sequence[Call]) -> dict[str, str] | None:
    current = current_call(calls)
    if current is None:
        return None
    call = current.merged()
    level = call.severity if is_medical(call.kind) else call.alarm_type
    return {"at": current.started.isoformat(), "level": level}


def _first_alarm(calls: Sequence[Call]) -> dict[str, Any] | None:
    """Return the newest call paged as a first alarm, from the page that said so."""
    first: dict[str, Call] = {}
    for call in sorted(calls, key=lambda c: c.paged_at):
        if call.alarm_type == FIRST_ALARM and not is_medical(call.kind):
            first.setdefault(call.repeat_of or call.key, call)
    if not first:
        return None
    call = max(first.values(), key=lambda c: c.paged_at)
    return {"at": local(call.paged_at).isoformat(), "mutual_aid": call.mutual_aid}


def _week(calls: Sequence[Call], now: datetime) -> dict[str, Any]:
    """Count the past 7 days, and compare once there is enough to compare with."""
    paged = [local(call.paged_at) for call in calls if not call.repeat_of]
    start = now - WEEK
    count = sum(at > start for at in paged)
    weeks = min((start - min(paged, default=now)) // WEEK, MOST_WEEKS)
    if weeks < FEWEST_WEEKS:
        return {"count": count, "usual": None, "pace": ""}
    usual = sum(start - weeks * WEEK <= at <= start for at in paged) / weeks
    pace = "usual"
    # One call more or less says nothing when there are only a few.
    if count >= usual * 1.5 and count - usual >= 2:
        pace = "busier"
    elif count <= usual / 2 and usual - count >= 2:
        pace = "quieter"
    return {"count": count, "usual": round(usual), "pace": pace}


def quick_stats(calls: Sequence[Call], now: datetime) -> dict[str, Any]:
    """Return the three numbers. Repeat pages count once, with their call."""
    ready = [call for call in calls if call.status != "working"]
    return {
        "last": _last_call(ready),
        "first_alarm": _first_alarm(ready),
        "week": _week(ready, now),
    }
