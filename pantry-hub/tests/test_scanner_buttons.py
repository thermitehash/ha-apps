"""0.4.7: Scanner buttons page (linking station firmware 0.5.0)."""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from pathlib import Path
from typing import Any

import pytest

from pantry_hub import buttons

from .conftest import BrokerHandle, FakeClock, eventually
from .fake_grocy import FakeGrocy
from .fake_ha import TOKEN, FakeHomeAssistant
from .rig import Observer, Rig
from .web_client import WebClient

STATION = "kroger_scanner"
BUTTONS = f"pantry_hub/linking/{STATION}/buttons"


def settings(**over: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        **buttons.DEFAULTS,
        "short_hold_s": 2.0,
        "long_hold_s": 5.0,
        "rfid": False,
        "version": "0.5.0",
    }
    data.update(over)
    return data


@pytest.fixture
async def observer(broker: BrokerHandle) -> AsyncIterator[Observer]:
    obs = Observer(broker.port)
    await obs.start()
    yield obs
    await obs.stop()


@pytest.fixture
async def rig(
    tmp_path: Path, grocy: FakeGrocy, broker: BrokerHandle, clock: FakeClock
) -> AsyncIterator[Rig]:
    r = Rig(tmp_path, grocy, broker, clock)
    yield r
    await r.stop()
    r.close()


async def start(rig: Rig, ha: FakeHomeAssistant) -> None:
    await rig.start(ha_url=ha.url, ha_token=TOKEN, ha_backoff_s=0.05)


# Pure helpers ----------------------------------------------------------------


def test_catalogue_matches_firmware_keys() -> None:
    """Keys and labels are the firmware's (include/link_mode.h)."""
    header = (
        Path(__file__).resolve().parents[2]
        / "esphome/linking-station/include/link_mode.h"
    ).read_text()
    for g in buttons.GESTURES:
        assert f'"{g.key}"' in header and f'"{g.label}"' in header
    for a in buttons.ACTIONS:
        assert f'"{a.key}"' in header and f'"{a.label}"' in header
    yaml = (
        Path(__file__).resolve().parents[2]
        / "esphome/linking-station/kroger-scanner.yaml"
    ).read_text()
    for a in buttons.ACTIONS:
        assert f"      - {a.label}\n" in yaml  # select options
    assert len(buttons.GESTURES) == 6 and len(buttons.ACTIONS) == 9
    assert buttons.DEFAULTS == {
        "single": "status",
        "double": "unload",
        "triple": "link",
        "quadruple": "print_instructions",
        "short_hold": "print_list",
        "long_hold": "stocktake",
    }


def test_parse_settings() -> None:
    got = buttons.parse_settings(json.dumps(settings(single="sync")).encode())
    assert got is not None
    assert got["single"] == "sync" and got["short_hold_s"] == 2.0
    # Unknown actions fall back to the default; junk is refused.
    got = buttons.parse_settings(b'{"single": "dance", "long_hold_s": "x"}')
    assert got is not None
    assert got["single"] == "status" and got["long_hold_s"] == 5.0
    assert got["rfid"] is False and got["version"] is None
    assert buttons.parse_settings(b"not json") is None
    assert buttons.parse_settings(b"[1]") is None


def test_hold_times_rules() -> None:
    assert buttons.hold_times(2, 5) == (2, 5)
    assert buttons.hold_times(4, 5) == (4, 5)
    for bad in ((4.5, 5), (0.5, 5), (2, 16), (6, 9), (2.2, 5)):
        with pytest.raises(ValueError):
            buttons.hold_times(*bad)


def test_instructions_list_current_buttons() -> None:
    title, text = buttons.instructions(settings())
    assert title == "Kroger Scanner - how to use"
    assert "Press once: Status check" in text
    assert "Press twice: Unload on/off" in text
    assert "Press 4 times: Print instructions" in text
    assert "Hold 2 s (white): Print grocery list" in text
    assert "Hold 5 s (amber): Stock-take on/off" in text
    assert "UNLOAD (slow green pulse)" in text and "LINK TAGS" in text
    # Changed buttons and times are what's printed; unused modes aren't explained.
    _, text = buttons.instructions(
        settings(
            double="sync",
            triple="nothing",
            long_hold="event",
            short_hold_s=3.0,
            long_hold_s=7.5,
        )
    )
    assert "Press twice: Sync Kroger cart now" in text
    assert "Press 3 times: Nothing" in text
    assert "Hold 3 s (white)" in text and "Hold 7.5 s (amber): Send event to HA" in text
    assert "UNLOAD" not in text and "STOCK-TAKE" not in text and "LINK TAGS" not in text
    # Receipt width: no line longer than 40 characters.
    assert max(len(line) for line in text.splitlines()) <= 40


# MQTT sync and actions --------------------------------------------------------


async def test_settings_sync_and_page_actions(
    rig: Rig, ha: FakeHomeAssistant, observer: Observer
) -> None:
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        state = await c.state()
        assert state["buttons"]["settings"] is None  # not reported yet
        assert state["buttons"]["station"] == STATION
        # The station publishes its settings (retained).
        await observer.publish(BUTTONS, settings(), retain=True)
        await eventually(lambda: STATION in rig.h.station_buttons)
        b = (await c.state())["buttons"]
        assert b["settings"]["double"] == "unload" and b["settings"]["rfid"] is False
        assert b["gestures"][0]["key"] == "single"
        # A dropdown change goes to the station (which republishes).
        r = await c.post("/buttons/set", gesture="double", action="sync")
        assert r["ok"] and r["message"] == "Double press: Sync Kroger cart now"
        await eventually(lambda: observer.last(BUTTONS + "/set") == {"double": "sync"})
        assert (await c.state())["buttons"]["settings"]["double"] == "sync"
        # A change made in HA (the select) arrives as a new message: last write wins.
        await observer.publish(BUTTONS, settings(double="event"), retain=True)
        await eventually(lambda: rig.h.station_buttons[STATION]["double"] == "event")
        # Hold times: checked like the firmware, then sent.
        r = await c.post("/buttons/hold", short_hold_s="4.5", long_hold_s="5")
        assert not r["ok"] and "1 s longer" in r["message"]
        r = await c.post("/buttons/hold", short_hold_s="3", long_hold_s="6.5")
        assert r["ok"]
        await eventually(
            lambda: (
                observer.last(BUTTONS + "/set")
                == {"short_hold_s": 3.0, "long_hold_s": 6.5}
            )
        )
        # Try it runs the gesture's action on the station.
        r = await c.post("/buttons/try", gesture="quadruple")
        assert r["ok"] and r["message"] == "Sent to the scanner: Print instructions"
        await eventually(
            lambda: observer.last(BUTTONS + "/run") == {"gesture": "quadruple"}
        )
        # Reset to defaults.
        r = await c.post("/buttons/reset")
        assert r["ok"]
        await eventually(lambda: observer.last(BUTTONS + "/set") == {"reset": True})
        # Bad input never reaches the station.
        for bad in (
            {"gesture": "quintuple", "action": "sync"},
            {"gesture": "single", "action": "x"},
        ):
            assert not (await c.post("/buttons/set", **bad))["ok"]
        assert not (await c.post("/buttons/try", gesture="nope"))["ok"]


async def test_print_instructions_from_station_and_ha_script(
    rig: Rig, ha: FakeHomeAssistant, observer: Observer
) -> None:
    printed: list[dict[str, Any]] = []

    async def print_text(data: dict[str, Any]) -> dict[str, Any]:
        printed.append(data)
        return {}

    ha.add_action("tiny_press", "print_text", print_text)
    await start(rig, ha)
    await observer.publish(BUTTONS, settings(single="sync"), retain=True)
    await eventually(lambda: STATION in rig.h.station_buttons)
    # The station's "Print instructions" sends its current settings.
    await observer.publish(
        f"pantry_hub/linking/{STATION}/print_instructions",
        settings(single="event"),
    )
    await eventually(lambda: len(printed) == 1)
    assert printed[0]["title"] == "Kroger Scanner - how to use"
    assert "Press once: Send event to HA" in printed[0]["text"]
    # The HA script wrapper publishes an empty message: the retained settings.
    await observer.publish(f"pantry_hub/linking/{STATION}/print_instructions", "")
    await eventually(lambda: len(printed) == 2)
    assert "Press once: Sync Kroger cart now" in printed[1]["text"]
    async with WebClient(rig.h) as c:
        # From the page, and with another print action.
        assert (await c.post("/buttons/print"))["ok"]
        assert len(printed) == 3
        r = await c.post("/buttons/print-action", print_action="not an action")
        assert not r["ok"]
        r = await c.post("/buttons/print-action", print_action="notify.printer")
        assert r["ok"]
        assert (await c.state())["buttons"]["print_action"] == "notify.printer"
        r = await c.post("/buttons/print")  # not registered in the fake HA
        assert not r["ok"] and "notify.printer failed" in r["message"]
