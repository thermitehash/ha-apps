"""Mutual aid: the box, the department and the list to choose from."""

from __future__ import annotations

from dataclasses import replace

import pytest

from fire_pages.__main__ import settings_from
from fire_pages.pipeline import Settings
from fire_pages.store import Call

from .conftest import SETTINGS, STAMP, Rig
from .test_app import needs_ffmpeg, run_call

PATH = f"/api/calls/{STAMP}/correct"
LISTED = replace(SETTINGS, departments=("Northville", "Southtown"))


def call(key: str = STAMP, **fields: str) -> Call:
    saved = Call(key, "2026-01-02T15:00:00", "test", status="done")
    saved.aid_to = fields.get("aid_to", "")
    return saved


@pytest.mark.parametrize("settings", [LISTED])
async def test_choosing_a_department(rig: Rig, settings: Settings) -> None:
    rig.pipeline.store.save(call())
    _, saved = await rig.post(PATH, json={"mutual_aid": True, "aid_to": " East  Fork "})
    assert (saved["mutual_aid"], saved["aid_to"]) == (True, "East Fork")
    assert rig.fake.lookups == []
    rig.pipeline.store.save(call("a", aid_to="southtown"))
    rig.pipeline.store.save(call("b", aid_to="southtown"))
    listed = (await (await rig.client.get("/api/calls")).json())["departments"]
    assert listed == ["southtown", "East Fork", "Northville"]
    # Without the box there is no department.
    _, saved = await rig.post(PATH, json={"mutual_aid": False, "aid_to": "East Fork"})
    assert (saved["mutual_aid"], saved["aid_to"]) == (False, "")


async def test_bad_answers(rig: Rig) -> None:
    rig.pipeline.store.save(call())
    for bad in (
        {"mutual_aid": "yes"},
        {"mutual_aid": True, "aid_to": 3},
        {"mutual_aid": True, "aid_to": "x" * 101},
    ):
        assert (await rig.post(PATH, json=bad))[0] == 400


@needs_ffmpeg
async def test_said_in_the_page(rig: Rig) -> None:
    rig.fake.transcript = "Mutual aid to Northville, field fire"
    done = await run_call(rig)
    assert (done["mutual_aid"], done["aid_to"]) == (True, "")
    assert "Mutual aid" in rig.fake.pushes[0][1]["message"]


def test_option() -> None:
    assert settings_from({"departments": [" Northville ", ""]}).departments == (
        "Northville",
    )
    assert settings_from({}).departments == ()
