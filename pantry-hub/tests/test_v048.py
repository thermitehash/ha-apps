"""v0.4.8: Unload without duplicates, the "New barcode" prompt, fridge/freezer."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from .conftest import BrokerHandle, FakeClock, eventually
from .fake_grocy import FakeGrocy
from .fake_ha import TOKEN, FakeHomeAssistant
from .fake_kroger import FakeKroger, item
from .rig import Observer, Rig
from .web_client import WebClient

BEANS = "049000028911"
BROTH = "051000012616"
UNKNOWN = "011110639271"
STATION = "kroger_scanner"
SCAN = f"pantry_hub/linking/{STATION}/scan"
RESULT = f"pantry_hub/linking/{STATION}/result"


def iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, UTC).isoformat().replace("+00:00", "Z")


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
    await rig.start(
        ha_url=ha.url,
        ha_token=TOKEN,
        picture_retry_delays=(),
        picture_spacing_s=0.0,
        ha_backoff_s=0.05,
        counted_idle=1.0,
    )
    assert rig.h.ha_events is not None
    await asyncio.wait_for(rig.h.ha_events.subscribed.wait(), 5)


async def rows(rig: Rig) -> list[dict[str, Any]]:
    assert rig.h.just_bought is not None
    return await rig.h.just_bought.rows()


def purchases(grocy: FakeGrocy) -> list[Any]:
    return [b for m, p, b in grocy.calls if m == "POST" and p.endswith("/add")]


# Unload: no duplicates ---------------------------------------------------------


async def test_unloading_a_whole_order_makes_no_duplicates(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    """The reported bug: scanning the delivered order added a second row each."""
    grocy.add_product("Beans", [BEANS])
    grocy.add_product("Broth", [BROTH])
    FakeKroger(ha).recent = [
        item(item_id="a", barcode=BEANS, name="Beans", received_at=iso(clock() - 60)),
        item(
            item_id="b",
            barcode=BROTH,
            name="Broth",
            quantity=2,
            received_at=iso(clock() - 60),
        ),
    ]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 2))
    async with WebClient(rig.h) as c:
        for code in (BEANS, BEANS, BEANS, BROTH, BROTH):
            reply = await c.post("/scan", barcode=code, mode="unload")
            assert "on your Kroger order" in reply["message"], reply
        # A third carton wasn't on the order: that one is new.
        reply = await c.post("/scan", barcode=BROTH, mode="unload")
        assert reply["message"] == "Just bought: Broth ×1"
    got = sorted((r["name"], r["source"], r["quantity"]) for r in await rows(rig))
    assert got == [
        ("Beans", "kroger", 3),
        ("Broth", "kroger", 2),
        ("Broth", "unload", 1),
    ]
    unloaded = {
        r["name"]: r["unloaded"] for r in await rows(rig) if r["source"] == "kroger"
    }
    assert unloaded == {"Beans": 3, "Broth": 2}
    assert purchases(grocy) == []  # nothing booked twice behind the scenes


async def test_unload_after_not_tagging_books_nothing_again(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    FakeKroger(ha).recent = [item(item_id="a", barcode=BEANS, received_at=iso(clock()))]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 1))
    row_id = (await rows(rig))[0]["id"]
    async with WebClient(rig.h) as c:
        await c.post("/bought/skip", row=row_id, add_stock="on")
        assert grocy.amount(beans.id) == 3
        reply = await c.post("/scan", barcode=BEANS, mode="unload")
        assert "already handled in Just bought (1 of 3 scanned)" in reply["message"]
    assert await rows(rig) == []
    assert grocy.amount(beans.id) == 3


async def test_old_handled_delivery_does_not_swallow_a_new_purchase(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    grocy.add_product("Beans", [BEANS])
    FakeKroger(ha).recent = [item(item_id="a", barcode=BEANS, received_at=iso(clock()))]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 1))
    row_id = (await rows(rig))[0]["id"]
    async with WebClient(rig.h) as c:
        await c.post("/bought/skip", row=row_id, add_stock="on")
        clock.advance(2 * 86400)  # bought again in a store two days later
        reply = await c.post("/scan", barcode=BEANS, mode="unload")
        assert reply["message"] == "Just bought: Kroger Black Beans ×1" or (
            reply["message"] == "Just bought: Beans ×1"
        )


async def _count(rig: Rig, n: int) -> bool:
    return len(await rows(rig)) == n


# New barcode prompt ------------------------------------------------------------


async def test_unknown_barcode_waits_then_is_booked_once_named(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    FakeKroger(ha)
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        r1 = await c.post("/scan", barcode=UNKNOWN, mode="unload")
        r2 = await c.post("/scan", barcode=UNKNOWN, mode="unload")
        assert r1["message"].startswith(f"New barcode {UNKNOWN}")
        state = await c.state()
        (needs,) = state["needs_product"]
        assert (needs["mode"], needs["pending"], needs["scans"]) == ("unload", 2, 2)
        assert r2["ok"]
        reply = await c.post(
            "/needs/create", barcode=UNKNOWN, name="Kroger Pepper Jack", location_id=2
        )
        assert reply["ok"], reply
        assert reply["message"].startswith("Created Kroger Pepper Jack. 2 scans:")
        state = await c.state()
        assert state["needs_product"] == []
    created = next(p for p in grocy.products.values() if UNKNOWN in p.barcodes)
    assert (created.name, created.location_id) == ("Kroger Pepper Jack", 2)
    got = [(r["name"], r["quantity"]) for r in await rows(rig)]
    assert got == [("Kroger Pepper Jack", 2)]


async def test_needs_create_rejects_empty_name(rig: Rig, ha: FakeHomeAssistant) -> None:
    FakeKroger(ha)
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/scan", barcode=UNKNOWN, mode="unload")
        reply = await c.post("/needs/create", barcode=UNKNOWN, name="  ")
        assert reply["ok"] is False and "Type what it is" in reply["message"]


async def test_station_scan_of_unknown_barcode_reports_and_waits(
    rig: Rig, ha: FakeHomeAssistant, observer: Observer
) -> None:
    FakeKroger(ha)
    await start(rig, ha)
    await observer.publish(SCAN, {"barcode": UNKNOWN, "mode": "unload"})
    await eventually(lambda: observer.last(RESULT) is not None)
    assert observer.last(RESULT)["status"] == "unknown_barcode"
    assert rig.store is not None
    (n,) = await rig.store.needs_product()
    assert (n.mode, n.pending) == ("unload", 1)


# Fridge and freezer -------------------------------------------------------------


async def test_cold_setting_books_fridge_items_without_tags(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    grocy.locations[3] = "Garage chest"
    milk = grocy.add_product("Milk", ["041900076641"])
    milk.location_id = 2  # Fridge
    peas = grocy.add_product("Peas", ["011110000123"])  # Kroger: Frozen
    grocy.add_product("Beans", [BEANS])
    kroger = FakeKroger(ha)
    kroger.add("011110000123", temperature="Frozen")
    kroger.recent = [
        item(
            item_id="m", barcode="041900076641", name="Milk", received_at=iso(clock())
        ),
        item(
            item_id="p", barcode="011110000123", name="Peas", received_at=iso(clock())
        ),
        item(item_id="b", barcode=BEANS, name="Beans", received_at=iso(clock())),
    ]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 3))
    async with WebClient(rig.h) as c:
        state = await c.state()
        assert state["cold"]["enabled"] is False
        cold = {loc["name"]: loc["cold"] for loc in state["cold"]["locations"]}
        assert cold == {"Pantry": False, "Fridge": True, "Garage chest": True}
        reply = await c.post("/settings/cold", on="1")
        assert reply["ok"], reply
    # Milk (fridge location) and peas (Kroger: frozen) were added to Grocy at
    # their own places; beans still wait for tags.
    names = [r["name"] for r in await rows(rig) if r["auto"] is None]
    assert names == ["Beans"]
    booked = {(b["location_id"], b["amount"]) for b in purchases(grocy)}
    assert booked == {(2, 3), (3, 3)}
    assert grocy.amount(milk.id, 2) == 3 and grocy.amount(peas.id, 3) == 3
    # An Unload scan of milk later counts against the booked delivery.
    async with WebClient(rig.h) as c:
        reply = await c.post("/scan", barcode="041900076641", mode="unload")
        assert "already added from your Kroger order" in reply["message"]
    assert grocy.amount(milk.id, 2) == 3


async def test_cold_locations_can_be_chosen(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    FakeKroger(ha)
    grocy.locations[3] = "Basement"
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/settings/cold", on="1")
        reply = await c.post("/settings/cold-locations", location_ids="3")
        assert reply["message"] == "Fridge and freezer: Basement"
        state = await c.state()
        assert state["cold"]["auto"] is False
        await c.post("/settings/cold-locations", location_ids="auto")
        state = await c.state()
        cold = [loc["name"] for loc in state["cold"]["locations"] if loc["cold"]]
        assert cold == ["Fridge"]


async def test_cold_off_changes_nothing(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    milk = grocy.add_product("Milk", ["041900076641"])
    milk.location_id = 2
    FakeKroger(ha).recent = [
        item(item_id="m", barcode="041900076641", name="Milk", received_at=iso(clock()))
    ]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 1))
    assert purchases(grocy) == []
    assert ha.rest("kroger_restock", "lookup_product") == []


# Unload switch -------------------------------------------------------------------


async def test_unload_switch_from_home_assistant(
    rig: Rig, ha: FakeHomeAssistant, observer: Observer
) -> None:
    FakeKroger(ha)
    await start(rig, ha)
    assert rig.h.scans is not None
    await observer.publish("pantry_hub/unload/set", b"ON")
    await eventually(
        lambda: rig.h.scans is not None and rig.h.scans.session is not None
    )
    assert rig.h.scans.session is not None and rig.h.scans.session.mode == "unload"
    assert rig.h.state()["unload"] is True
    await observer.publish("pantry_hub/unload/set", b"OFF")
    await eventually(lambda: rig.h.scans is not None and rig.h.scans.session is None)
    assert rig.h.state()["unload"] is False


# Best-by dates while unloading ---------------------------------------------------


async def test_best_by_changes_booked_units_and_later_bookings(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    """Heather: "Let me set best if used by dates optionally on Intake scan"."""
    milk = grocy.add_product("Milk", ["041900076641"])
    milk.location_id = 2  # Fridge: booked straight away with the cold setting
    beans = grocy.add_product("Beans", [BEANS])
    kroger = FakeKroger(ha)
    kroger.recent = [
        item(
            item_id="m", barcode="041900076641", name="Milk", received_at=iso(clock())
        ),
    ]
    await start(rig, ha)
    await eventually(lambda: _count(rig, 1))
    async with WebClient(rig.h) as c:
        await c.post("/settings/cold", on="1")
        assert grocy.amount(milk.id, 2) == 3
        # Booked without a date and no default days: never expires, not today.
        assert {e.best_before_date for e in grocy.entries} == {"2999-12-31"}
        scan = await c.post("/scan", barcode="041900076641", mode="unload")
        assert scan["product_id"] == milk.id and scan["status"] == "added"
        state = await c.state()
        assert state["scan"]["last"]["product_id"] == milk.id
        # No product id: the item just scanned.
        reply = await c.post("/unload/best-by", date="2027-01-20")
        assert reply["ok"], reply
        assert reply["message"] == "Milk: best by Jan 20 (3 units in Grocy updated)"
        assert {e.best_before_date for e in grocy.entries} == {"2027-01-20"}
        # A tagged product: the date waits for the booking (Not tagging here).
        await c.post("/scan", barcode=BEANS, mode="unload")
        reply = await c.post("/unload/best-by", product_id=beans.id, date="2027-06-01")
        assert reply["message"] == "Beans: best by Jun 1 (0 units in Grocy updated)"
        state = await c.state()
        assert state["scan"]["best_by"] == {
            str(milk.id): "2027-01-20",
            str(beans.id): "2027-06-01",
        }
        (row,) = [r for r in await rows(rig) if r["auto"] is None]
        await c.post("/bought/skip", row=row["id"], add_stock="on")
    assert purchases(grocy)[-1]["best_before_date"] == "2027-06-01"


async def test_best_by_is_optional_validated_and_forgotten_after_a_day(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    beans.default_best_before_days = 10
    FakeKroger(ha)
    await start(rig, ha)
    assert rig.h.best_by is not None
    async with WebClient(rig.h) as c:
        none = await c.post("/unload/best-by", date="2027-01-20")
        assert none["ok"] is False and "Scan an item first" in none["message"]
        await c.post("/scan", barcode=BEANS, mode="unload")
        bad = await c.post("/unload/best-by", date="next week")
        assert bad["ok"] is False
        await c.post("/unload/best-by", product_id=beans.id, date="2027-01-20")
        assert await rig.h.best_by.date_for(beans.id) == "2027-01-20"
        cleared = await c.post("/unload/best-by", product_id=beans.id, date="")
        assert cleared["message"] == "Beans: best-by date cleared for the next units"
        # Back to the product's default best-before days.
        expected = datetime.fromtimestamp(clock() + 10 * 86400, UTC).date().isoformat()
        assert await rig.h.best_by.date_for(beans.id) == expected
        await c.post("/unload/best-by", product_id=beans.id, date="2027-01-20")
        clock.advance(86400 + 1)
        assert rig.h.best_by.remembered(beans.id) is None
        assert (await c.state())["scan"]["best_by"] == {}


async def test_best_by_leaves_older_stock_alone(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    beans.default_best_before_days = -1
    FakeKroger(ha)
    await start(rig, ha)
    assert rig.client is not None
    await rig.client.add(beans.id, location_id=1, best_before="2026-03-01", note="old")
    grocy.entries[-1].purchased_date = "2020-01-01"
    async with WebClient(rig.h) as c:
        await c.post("/scan", barcode=BEANS, mode="unload")
        reply = await c.post("/unload/best-by", product_id=beans.id, date="2027-01-20")
        assert reply["message"].endswith("(0 units in Grocy updated)")
    assert grocy.entries[-1].best_before_date == "2026-03-01"
