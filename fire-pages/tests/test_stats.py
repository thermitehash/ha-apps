"""The three quick numbers at the top of the page."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest

from fire_pages.stats import quick_stats
from fire_pages.store import Call

from .conftest import Rig

NOW = datetime(2026, 6, 30, 12, 0).astimezone()


def ago(days: float, key: str = "", **fields: Any) -> Call:
    at = (NOW - timedelta(days=days)).replace(tzinfo=None).isoformat()
    whole: dict[str, Any] = {"status": "done", "kind": "fire_alarm"} | fields
    return Call(key or f"c{days}", at, "test", **whole)


def test_nothing_saved() -> None:
    assert quick_stats([], NOW) == {
        "last": None,
        "first_alarm": None,
        "week": {"count": 0, "usual": None, "pace": ""},
    }


def test_last_call_and_first_alarm() -> None:
    calls = [
        ago(0.01, status="working"),
        ago(1.0, repeat_of="main", severity="Delta", kind="medical"),
        ago(1.1, "main", kind="medical"),
        # Raised by its second page, and paged once more after that.
        ago(3.0, repeat_of="big", alarm_type="First Alarm"),
        ago(3.1, repeat_of="big", alarm_type="First Alarm", mutual_aid=True),
        ago(3.2, "big", alarm_type="Still"),
        ago(9.0, alarm_type="First Alarm"),
    ]
    stats = quick_stats(calls, NOW)
    assert stats["last"]["level"] == "Delta"
    assert datetime.fromisoformat(stats["last"]["at"]) == NOW - timedelta(days=1.1)
    alarm = stats["first_alarm"]
    assert datetime.fromisoformat(alarm["at"]) == NOW - timedelta(days=3.1)
    assert alarm["mutual_aid"] is True
    # Repeats count once.
    assert stats["week"]["count"] == 2


@pytest.mark.parametrize(
    ("this_week", "before", "weeks", "pace"),
    [
        (6, 4, 3, ""),
        (6, 4, 4, "busier"),
        (5, 4, 4, "usual"),
        (2, 4, 4, "quieter"),
        (2, 1, 4, "usual"),
        (0, 1, 4, "usual"),
        (6, 4, 20, "busier"),
    ],
)
def test_pace(this_week: int, before: int, weeks: int, pace: str) -> None:
    calls = [ago(0.5 + i / 2) for i in range(this_week)]
    # The oldest sits right at the start of the first whole week.
    calls += [
        ago(7 * week + 7 - i, f"w{week}-{i}")
        for week in range(1, weeks + 1)
        for i in range(before)
    ]
    stats = quick_stats(calls, NOW)["week"]
    assert (stats["count"], stats["pace"]) == (this_week, pace)
    assert stats["usual"] == (before if pace else None)


async def test_the_page_gets_them(rig: Rig) -> None:
    body = await (await rig.client.get("/api/calls")).json()
    assert body["stats"]["last"] is None
