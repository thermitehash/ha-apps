"""The latest call, its repeats, the sensors and adding the card."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any

import pytest

from fire_pages.card import card_url, install_card
from fire_pages.current import current_call
from fire_pages.history import History
from fire_pages.sensors import LAST_CALL, RECENT, STATUS, Broker, Sensors, states
from fire_pages.store import Call

from .conftest import Rig

NINE = "2026-01-02T09:00:00"


def made(key: str, paged_at: str = NINE, **fields: Any) -> Call:
    call = Call(key, paged_at, "test", status="done")
    for name, value in fields.items():
        setattr(call, name, value)
    return call


def test_a_repeat_keeps_the_call_and_its_start() -> None:
    first = made("a", kind="medical", nature="Falls", details="Fell.", age="83")
    first.corrected = {"cross_streets": "Oak"}
    again = made(
        "b",
        "2026-01-02T09:12:00",
        kind="medical",
        repeat_of="a",
        nature="Chest Pain",
        severity="Delta",
        business="Example Care Home",
        address="12 Example Street",
        address_sure=True,
        cross_streets="Elm",
        details="Now unresponsive.",
    )
    current = current_call([again, first])
    assert current is not None
    view = current.view(History([], ""), patient=True)
    assert view["title"] == "83 yo, Falls"
    assert view["started"].startswith(NINE)
    assert [at[:19] for at in view["repeats"]] == ["2026-01-02T09:12:00"]
    # It fills gaps, and leaves what is known or was corrected alone.
    assert (view["level"], view["business"]) == ("Delta", "Example Care Home")
    assert (view["address"], view["cross_streets"]) == ("12 Example Street", "")
    assert view["details"] == ["Fell.", "Now unresponsive."]
    # The saved call itself isn't changed.
    assert (first.severity, first.address) == ("", "")
    hidden = current.view(History([], ""), patient=False)
    assert (hidden["title"], hidden["details"]) == ("Medical call", [])
    assert "83" not in str(hidden)


def test_a_repeat_brings_the_level() -> None:
    """A page without EMD may be followed by one with a level, not by none."""
    first = made("a", kind="medical", severity="No EMD")
    again = made("b", "2026-01-02T09:12:00", repeat_of="a", kind="medical")
    for level, shown in (("Delta", "Delta"), ("", "No EMD")):
        again.severity = level
        current = current_call([again, first])
        assert current is not None
        assert current.merged().severity == shown
    first.corrected = {"severity": ""}
    again.severity = "Delta"
    current = current_call([again, first])
    assert current is not None
    assert current.merged().severity == "No EMD"


def test_the_newest_call_shows() -> None:
    old = made("a", address="12 Example Street")
    # The same address again without being a repeat is a call of its own.
    new = made("b", "2026-01-02T15:00:00", address="12 Example Street")
    late_repeat = made("c", "2026-01-02T15:30:00", repeat_of="a")
    # Until it is read, a page may still turn out to be a repeat.
    reading = made("d", "2026-01-02T16:00:00", status="working")
    current = current_call([old, new, late_repeat, reading])
    assert current is not None
    assert (current.call.key, current.repeats) == ("b", ())
    assert current_call([reading]) is None


def test_corrected_places_win() -> None:
    first = made("a", address="1 A Street", corrected={"address": "2 A Street"})
    again = made("b", repeat_of="a", address="9 B Street", address_sure=True)
    current = current_call([first, again])
    assert current is not None
    assert current.merged().address == "1 A Street"


def test_sensor_states(rig: Rig) -> None:
    nine = datetime.fromisoformat(NINE).astimezone()
    assert states(rig.pipeline, nine)[0] == {LAST_CALL: "None", RECENT: "OFF"}
    rig.pipeline.store.save(made("a", address="12 Example Street"))
    now, wait = states(rig.pipeline, nine + timedelta(minutes=90))
    assert now == {LAST_CALL: nine.isoformat(), RECENT: "ON"}
    assert wait == 30 * 60
    # A repeat, or an old page added later, doesn't move it.
    rig.pipeline.store.save(made("b", "2026-01-02T09:20:00", repeat_of="a"))
    rig.pipeline.store.save(made("c", "2025-12-01T09:00:00"))
    assert states(rig.pipeline, nine + timedelta(minutes=121))[0] == {
        LAST_CALL: nine.isoformat(),
        RECENT: "OFF",
    }


async def test_sensors_report_changes(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[tuple[str, str]] = []

    class Client:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            assert kwargs["will"].topic == STATUS

        async def __aenter__(self) -> Client:
            return self

        async def __aexit__(self, *args: object) -> None: ...

        async def subscribe(self, topic: str, qos: int) -> None: ...

        async def publish(self, topic: str, text: str, **kwargs: Any) -> None:
            assert kwargs["retain"]
            sent.append((topic, text))

        @property
        async def messages(self) -> AsyncIterator[Any]:
            await asyncio.Event().wait()
            yield

    monkeypatch.setattr("aiomqtt.Client", Client)
    link = Sensors(rig.pipeline, Broker("broker"), "9.9.9")
    link.start()
    async with asyncio.timeout(5):
        while (RECENT, "OFF") not in sent:
            await asyncio.sleep(0.01)
        now = datetime.now().isoformat(timespec="seconds")
        rig.pipeline.store.save(made("a", now, address="12 Example Street"))
        while (RECENT, "ON") not in sent:
            await asyncio.sleep(0.01)
    await link.stop()
    assert sent[-1] == (STATUS, "offline")
    # History is recorded, so nothing about the call goes there.
    assert "Example Street" not in str(sent)


async def test_card_data(rig: Rig) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    call = made("a", now, kind="medical", age="83", nature="Falls", details="Fell.")
    rig.pipeline.store.save(call)
    body = await (await rig.client.get("/api/current")).json()
    assert (body["recent"], body["reading"]) == (True, False)
    assert (body["call"]["title"], body["call"]["details"]) == ("Medical call", [])
    body = await (await rig.client.get("/api/current?patient=1")).json()
    assert body["call"]["title"] == "83 yo, Falls"


async def test_the_card_is_added_once(rig: Rig) -> None:
    fake = rig.fake
    fake.resources = [{"id": "x", "url": "/local/other.js", "type": "module"}]
    assert await install_card(rig.ha, "abc_fire_pages", "1.0.0")
    assert await install_card(rig.ha, "abc_fire_pages", "1.0.0")
    first = card_url("abc_fire_pages", "1.0.0")
    assert [r["url"] for r in fake.resources] == ["/local/other.js", first]
    fake.resources.append({"id": "extra", "url": first, "type": "module"})
    assert await install_card(rig.ha, "abc_fire_pages", "1.0.1")
    assert [r["url"] for r in fake.resources] == [
        "/local/other.js",
        card_url("abc_fire_pages", "1.0.1"),
    ]
    fake.resources = None
    assert not await install_card(rig.ha, "abc_fire_pages", "1.0.1")
