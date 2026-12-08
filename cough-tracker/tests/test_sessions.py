from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

from cough_tracker.sessions import (
    NAP,
    NIGHT,
    Session,
    Store,
    classify,
    episodes,
    longest_quiet_s,
    summarize,
)

TZ = ZoneInfo("America/Chicago")


def ts(day: int, hh: int, mm: int = 0, ss: int = 0) -> float:
    return datetime(2026, 12, day, hh, mm, ss, tzinfo=TZ).timestamp()


def test_classify_night_and_nap() -> None:
    s, e = time(16), time(4)
    assert classify(datetime(2026, 12, 7, 19, 0, tzinfo=TZ), s, e) == NIGHT
    assert classify(datetime(2026, 12, 8, 1, 0, tzinfo=TZ), s, e) == NIGHT
    assert classify(datetime(2026, 12, 7, 13, 0, tzinfo=TZ), s, e) == NAP
    assert classify(datetime(2026, 12, 7, 13, 0, tzinfo=TZ), time(9), time(12)) == NAP


def test_episodes_and_quiet() -> None:
    assert episodes([], 30) == 0
    assert episodes([0, 5, 10, 100, 200, 210], 30) == 3
    spans = [(0.0, 1000.0), (2000.0, 2600.0)]
    # Gaps: 0-100, 100-900, 900-1000 | 2000-2600 (no coughs) -> 800 s.
    assert longest_quiet_s(spans, [100, 900]) == 800
    assert longest_quiet_s(spans, []) == 1000


def test_summary_of_a_night_across_midnight() -> None:
    s = Session(start=ts(7, 19), kind=NIGHT)
    s.listen(ts(7, 19))
    s.coughs += [ts(7, 19, 30), ts(7, 19, 30, 5), ts(8, 2, 15)]
    s.pause(ts(7, 23))
    s.listen(ts(7, 23, 30))
    s.pause(ts(8, 7))
    s.end = ts(8, 7)
    out = summarize(s, ts(8, 7, 10), TZ, 30)
    assert out["date"] == "2026-12-07"
    assert out["coughs"] == 3
    assert out["episodes"] == 2
    assert out["listening_minutes"] == 4 * 60 + 450
    assert out["coughs_per_hour"] == round(3 / ((4 * 60 + 450) / 60), 1)
    hourly = dict(out["hourly"])
    assert hourly["19:00"] == 2 and hourly["02:00"] == 1 and hourly["23:00"] == 0
    # 02:15 -> 07:00 is the longest quiet stretch.
    assert out["longest_quiet_minutes"] == 4 * 60 + 45


def test_store_persists_recovers_and_finishes(tmp_path: Path) -> None:
    path = tmp_path / "sessions.json"
    store = Store(path, keep_days=90)
    store.current = Session(start=ts(7, 19), kind=NIGHT)
    store.current.listen(ts(7, 19))
    store.current.coughs.append(ts(7, 20))
    store.save()
    # Restart: the open span is closed at the last save time.
    again = Store(path, keep_days=90)
    again.recover(saved_at=ts(7, 21))
    assert again.current is not None
    assert again.current.spans == [[ts(7, 19), ts(7, 21)]]
    summary = again.finish(ts(7, 22), TZ, 30)
    assert summary is not None and summary["coughs"] == 1
    assert summary["end"].startswith("2026-12-07T21:00")
    assert again.latest(NIGHT) == summary
    assert again.recent(NIGHT, 14)[0]["coughs"] == 1
    assert again.latest(NAP) is None


def test_store_drops_sessions_under_a_minute_and_old_ones(tmp_path: Path) -> None:
    store = Store(tmp_path / "s.json", keep_days=7)
    store.history = [{"date": "2000-01-01", "kind": NIGHT}]
    store.current = Session(start=1000.0, kind=NAP)
    store.current.listen(1000.0)
    store.finish(1030.0, TZ, 30)
    assert store.history == []


def test_corrupt_file_starts_fresh(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    path.write_text("{not json")
    store = Store(path, keep_days=90)
    assert store.current is None and store.history == []


def test_ten_minute_slots_and_gaps() -> None:
    s = Session(start=ts(7, 19, 4), kind=NIGHT)
    s.listen(ts(7, 19, 4))
    s.coughs += [ts(7, 19, 5), ts(7, 19, 9, 59), ts(7, 19, 25), ts(7, 20, 1)]
    s.pause(ts(7, 19, 40))
    s.listen(ts(7, 19, 55))
    out = summarize(s, ts(7, 20, 3), TZ, 30)
    # Slots start at 19:00 (aligned), through the slot holding 20:03.
    assert out["slot_start"].startswith("2026-12-07T19:00:00")
    assert out["slot_minutes"] == 10
    assert out["slots"] == [2, 0, 1, 0, 0, 0, 1]
    assert out["gaps"] == [["2026-12-07T19:40:00-06:00", "2026-12-07T19:55:00-06:00"]]
    assert out["updated"].startswith("2026-12-07T20:03")
