"""The settings chosen on the page."""

from __future__ import annotations

import os
from pathlib import Path
import time

import pytest

from fire_pages.prefs import MAX_DAYS, Prefs, PrefsFile
from fire_pages.store import Call

from .conftest import Rig


def add(rig: Rig, key: str, status: str = "done", **fields: object) -> None:
    call = Call(key, "2020-01-02T15:00:00", "test", status=status)
    call.kind, call.nature, call.address = "fire_alarm", "Alarm", "12 Example Street"
    call.address_sure, call.latitude, call.longitude = True, 40.0, -89.0
    for name, value in fields.items():
        setattr(call, name, value)
    rig.pipeline.store.save(call)
    rig.pipeline.store.save_audio(key, b"x" * 1000)
    old = time.time() - 8 * 86400
    path = rig.pipeline.store.audio(key)
    assert path is not None
    os.utime(path, (old, old))


async def test_a_call_that_needs_help_keeps_its_recording(rig: Rig) -> None:
    add(rig, "settled")
    add(rig, "unclear", address_sure=False)
    add(rig, "failed", status="failed", error="No text")
    rig.pipeline.store.save(Call("fresh", "2020-01-01T15:00:00", "test"))
    rig.pipeline.store.save_audio("fresh", b"x")
    rig.pipeline.prune()
    store = rig.pipeline.store
    kept = {c.key for c in store.all() if store.audio(c.key)}
    assert kept == {"unclear", "failed", "fresh"}
    assert store.get("settled") is not None
    body = await (await rig.client.get("/api/calls")).json()
    assert body["recordings"] == {"count": 3, "bytes": 2001, "waiting": 1}
    # Once it's settled, the recording goes.
    await rig.post("/api/calls/unclear/correct", json={"address_right": True})
    rig.pipeline.prune()
    assert store.audio("unclear") is None


async def test_settings_are_saved(rig: Rig) -> None:
    status, body = await rig.post("/api/settings", json={"audio_days": 30})
    assert (status, body) == (200, {"audio_days": 30, "recent_minutes": 120})
    path = rig.pipeline.store.root.parent / "settings.json"
    assert PrefsFile(path).now == Prefs(audio_days=30)
    # Settings saved by 0.8.0 had only the days.
    path.write_text('{"audio_days": 14}')
    assert PrefsFile(path).now == Prefs(audio_days=14)
    for bad in (0, 366, "7", True, None, 1.5):
        assert (await rig.post("/api/settings", json={"audio_days": bad}))[0] == 400
    assert (await rig.post("/api/settings", json={"recent_minutes": 1441}))[0] == 400


@pytest.mark.parametrize("text", ["{", "[]", '{"audio_days": 0}'])
def test_damaged_settings_delete_nothing_early(tmp_path: Path, text: str) -> None:
    (tmp_path / "settings.json").write_text(text)
    assert PrefsFile(tmp_path / "settings.json").now.audio_days == MAX_DAYS
