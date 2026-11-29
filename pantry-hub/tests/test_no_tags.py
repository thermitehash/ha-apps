"""v0.4.6: products without RFID tags ("No tags" tracking mode)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from pantry_hub.store import Link

from .conftest import BrokerHandle, FakeClock, eventually
from .fake_grocy import Entry, FakeGrocy
from .fake_ha import TOKEN, FakeHomeAssistant
from .fake_kroger import FakeKroger, item
from .rig import Observer, Rig
from .test_just_bought import iso
from .web_client import WebClient

STATION = "kroger_scanner"
TAG = f"pantry_hub/linking/{STATION}/tag"
RESULT = f"pantry_hub/linking/{STATION}/result"
START = f"pantry_hub/linking/{STATION}/start"
EPCS = [f"E2801170000006{i:010X}" for i in range(1, 9)]
PANTRY, FRIDGE = 1, 2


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


def stock(grocy: FakeGrocy, product_id: int, amount: float, location: int = 1) -> None:
    grocy.entries.append(
        Entry(f"seed{len(grocy.entries)}", product_id, amount, location, "seed", None)
    )


async def tag_and_arrive(rig: Rig, product: Any, *epcs: str) -> None:
    assert rig.store is not None
    for epc in epcs:
        await rig.store.create_link(
            Link(epc, product.id, product.name, rig.clock()), location_id=1
        )
    await rig.arrive(*epcs)
    await rig.idle()


async def pantry_item(c: WebClient, product_id: int) -> dict[str, Any] | None:
    state = await c.state()
    for i in state["pantry"]["items"]:
        if i["product_id"] == product_id:
            return dict(i)
    return None


async def test_switch_to_no_tags_unlinks_keeps_history_clears_allowance(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    salt = grocy.add_product("Salt", ["4001"])
    stock(grocy, salt.id, 1)  # one unit booked without a tag
    await start(rig, ha)
    store = rig.store
    assert store is not None
    await tag_and_arrive(rig, salt, EPCS[0], EPCS[1])
    assert grocy.amount(salt.id) == 3
    await store.add_allowance(salt.id, 1, clock(), "not_tagging")
    async with WebClient(rig.h) as c:
        r = await c.post("/product/tracking", product_id=salt.id, mode="none")
        assert r["ok"], r
        assert "2 tags unlinked" in r["message"]
        # Tags unlinked, their history kept; allowance gone; stock unchanged.
        assert [lk for lk in await store.links() if lk.product_id == salt.id] == []
        history = await store.link_history(salt.id)
        assert sorted(h["epc"] for h in history) == [EPCS[0], EPCS[1]]
        assert {h["reason"] for h in history} == {"no_tags"}
        assert all(h["linked_at"] and h["unlinked_at"] for h in history)
        assert await store.allowance_units(clock()) == {}
        assert grocy.amount(salt.id) == 3
        # Trying to book an allowance for it does nothing.
        assert await store.add_allowance(salt.id, 2, clock(), "stocktake") == 0
        assert await store.allowance_units(clock()) == {}
        # The pantry shows it as a No-tags row with Grocy's pantry amount.
        await eventually(
            lambda: (
                rig.h.grocy_untagged is not None
                and rig.h.grocy_untagged.no_tag_amounts.get(salt.id) == 3
            )
        )
        row = await pantry_item(c, salt.id)
        assert row is not None
        assert row["tracking"] == "none" and row["quantity"] == 3
        state = await c.state()
        assert state["tracking"]["counts"] == {"rfid": 0, "none": 1}
        assert state["tracking"]["modes"] == {str(salt.id): "none"}
        assert ["No-tags products", "1"] in state["diagnostics"]
        # Never "In Grocy, not tagged".
        assert all(r["product_id"] != salt.id for r in state["grocy_untagged"]["rows"])
        # The old tags leaving the pantry don't consume anything.
        clock.advance(61)
        await rig.read_until_state(EPCS[0], "unknown")
        await rig.idle()
        assert grocy.amount(salt.id) == 3
        assert grocy.count_calls("POST", "/consume") == 0
    # The mode survives a restart.
    await rig.stop()
    await start(rig, ha)
    assert rig.h.is_no_tags(salt.id)


async def test_switch_back_to_rfid_tag_them_never_double_counts(
    rig: Rig,
    ha: FakeHomeAssistant,
    grocy: FakeGrocy,
    observer: Observer,
    clock: FakeClock,
) -> None:
    rice = grocy.add_product("Rice", ["4002"])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=rice.id, mode="none")
        await c.post("/product/adjust", product_id=rice.id, op="add")
        await c.post("/product/adjust", product_id=rice.id, op="add")
        assert grocy.amount(rice.id) == 2
        r = await c.post("/product/tracking", product_id=rice.id, mode="rfid")
        assert r["ok"] and "RFID tags" in r["message"]
        assert not rig.h.is_no_tags(rice.id)
        # Its stock now waits under "In Grocy, not tagged" with Tag them.
        assert rig.h.grocy_untagged is not None
        await rig.h.grocy_untagged.refresh()
        assert rig.h.grocy_untagged.count(rice.id) == 2
        r = await c.post("/grocy-stock/tag", product_id=rice.id)
        assert r["ok"], r
    await eventually(lambda: observer.last(START) == {"barcode": "4002", "count": 2})
    for i, epc in enumerate(EPCS[:2], start=1):
        await observer.publish(TAG, {"epc": epc, "rssi": -40})
        await eventually(lambda i=i: len(observer.json(RESULT)) == i)  # type: ignore[misc]
    for epc in EPCS[:2]:
        await rig.arrive(epc)
        await rig.idle()
    assert grocy.amount(rice.id) == 2  # already in stock: nothing added twice
    # A new third unit still adds.
    await tag_and_arrive(rig, rice, EPCS[2])
    assert grocy.amount(rice.id) == 3


async def test_no_tags_never_waits_for_tags_nor_books_allowance(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", ["049000028911"])
    oats = grocy.add_product("Oats", ["4003"])
    await start(rig, ha)
    store = rig.store
    assert store is not None
    received = item(
        item_id="nt-1", barcode="049000028911", quantity=2, received_at=iso(clock())
    )
    await ha.fire_event("kroger_restock_received", received)
    async with WebClient(rig.h) as c:
        await eventually(lambda: rig.h.just_bought is not None)

        async def rows() -> list[dict[str, Any]]:
            return list((await c.state())["just_bought"]["rows"])

        for _ in range(100):
            if await rows():
                break
            await rig.idle()
        bought = await rows()
        assert len(bought) == 1
        # "Never tag this product" from Not tagging: books the units once,
        # sets No tags, no allowance.
        r = await c.post(
            "/bought/skip", row=bought[0]["id"], add_stock="on", never_tag="on"
        )
        assert r["ok"], r
        assert "No tags" in r["message"]
        assert rig.h.is_no_tags(beans.id)
        assert grocy.amount(beans.id) == 2
        assert await store.allowance_units(clock()) == {}
        # A later delivery of it never waits for tags.
        later = item(
            item_id="nt-2", barcode="049000028911", quantity=1, received_at=iso(clock())
        )
        await ha.fire_event("kroger_restock_received", later)
        for _ in range(20):
            await rig.idle()
        # Booked automatically (Q1): listed as added, nothing to tag.
        await eventually(lambda: grocy.amount(beans.id) == 3)
        assert [r["auto_text"] for r in await rows()] == ["Added to Grocy (No tags)"]
        # Stock-take counts it (inventory correction) without an allowance.
        await c.post("/product/tracking", product_id=oats.id, mode="none")
        stock(grocy, oats.id, 5)
        stock(grocy, oats.id, 4, FRIDGE)
        for _ in range(2):
            r = await c.post("/scan", barcode="4003", mode="stocktake")
            assert "(No tags)" in r["message"]
        await c.post("/stocktake/finish")
        state = await c.state()
        review = {r["product_id"]: r for r in state["stocktake"]["review"]}
        assert review[oats.id]["counted"] == 2
        r = await c.post("/stocktake/apply", how="set")
        assert r["ok"], r
        assert grocy.amount(oats.id) == 2
        assert grocy.amount(oats.id, FRIDGE) == 4  # Pantry location only
        assert await store.allowance_units(clock()) == {}
        r = await c.post("/stocktake/tag", product_id=oats.id)
        assert not r["ok"] and "No tags" in r["message"]
        # Tag them refuses it too.
        r = await c.post("/grocy-stock/tag", product_id=oats.id)
        assert not r["ok"] and "No tags" in r["message"]


async def test_stray_tag_linked_to_no_tags_product_is_a_conflict(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    flour = grocy.add_product("Flour", ["4004"])
    stock(grocy, flour.id, 2)
    await start(rig, ha)
    store = rig.store
    assert store is not None
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=flour.id, mode="none")
        # Linking through Pantry Hub is refused …
        r = await c.post("/relink", epc=EPCS[3], target=f"#{flour.id}")
        assert not r["ok"] and "No tags" in r["message"]
        # … but a stray link (e.g. an old database) is read by the reader.
        await store.create_link(
            Link(EPCS[3], flour.id, "Flour", clock()), location_id=1
        )
        await rig.arrive(EPCS[3])
        await rig.idle()
        assert grocy.amount(flour.id) == 2
        assert grocy.count_calls("POST", "/add") == 0
        state = await c.state()
        assert [x["epc"] for x in state["tracking"]["conflicts"]] == [EPCS[3]]
        titles = [i["title"] for i in state["health"]["issues"]]
        assert "1 tag linked to a No-tags product" in titles
        # Not counted as a tagged pantry item either.
        row = await pantry_item(c, flour.id)
        assert row is not None and row["tracking"] == "none" and row["epcs"] == []
        # Leaving: no consume.
        clock.advance(61)
        await rig.read_until_state(EPCS[3], "unknown")
        await rig.idle()
        assert grocy.amount(flour.id) == 2
        assert grocy.count_calls("POST", "/consume") == 0
        # Unlink clears the conflict.
        await c.post("/unlink", epc=EPCS[3])
        assert (await c.state())["tracking"]["conflicts"] == []


async def test_minus_plus_used_up_and_undo_touch_pantry_only(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    sugar = grocy.add_product("Sugar", ["4005"])
    tagged = grocy.add_product("Tea", ["4006"])
    stock(grocy, sugar.id, 3)
    stock(grocy, sugar.id, 2, FRIDGE)
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        r = await c.post("/product/adjust", product_id=tagged.id, op="add")
        assert not r["ok"] and "reader" in r["message"]
        await c.post("/product/tracking", product_id=sugar.id, mode="none")
        r = await c.post("/product/adjust", product_id=sugar.id, op="add")
        assert r["ok"] and r["undo"], r
        assert grocy.amount(sugar.id) == 4
        r = await c.post("/product/adjust", product_id=sugar.id, op="consume")
        assert r["ok"] and r["message"] == "Used 1 × Sugar"
        assert grocy.amount(sugar.id) == 3
        u = await c.post("/product/undo", token=r["undo"])
        assert u["ok"] and u["message"] == "Undone: Used 1 × Sugar"
        assert grocy.amount(sugar.id) == 4
        # A token works once.
        again = await c.post("/product/undo", token=r["undo"])
        assert not again["ok"] and "Too late" in again["message"]
        r = await c.post("/product/adjust", product_id=sugar.id, op="used_up")
        assert r["ok"] and "used up (4)" in r["message"]
        assert grocy.amount(sugar.id) == 0
        assert grocy.amount(sugar.id, FRIDGE) == 2  # never touched
        r2 = await c.post("/product/adjust", product_id=sugar.id, op="consume")
        assert not r2["ok"] and "No Sugar in the pantry" in r2["message"]
        u = await c.post("/product/undo", token=r["undo"])
        assert u["ok"]
        assert grocy.amount(sugar.id) == 4
        assert grocy.amount(sugar.id, FRIDGE) == 2
        # Undo expires.
        r = await c.post("/product/adjust", product_id=sugar.id, op="add")
        token = r["undo"]
        entry = rig.h._undo[token]
        rig.h._undo[token] = (entry[0], rig.h.monotonic() - 1, entry[2])
        late = await c.post("/product/undo", token=token)
        assert not late["ok"]
        assert grocy.amount(sugar.id) == 5


async def test_use_mode_consumes_one_per_scan(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, observer: Observer
) -> None:
    pasta = grocy.add_product("Pasta", ["4007"])
    tea = grocy.add_product("Tea", ["4008"])
    stock(grocy, pasta.id, 3)
    stock(grocy, pasta.id, 1, FRIDGE)
    stock(grocy, tea.id, 2)
    await start(rig, ha)
    assert rig.store is not None
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=pasta.id, mode="none")
        r = await c.post("/scan/start", mode="use")
        assert r["ok"] and r["message"].startswith("Use:")
        assert observer.json(f"pantry_hub/linking/{STATION}/mode") == []
        r = await c.post("/scan", barcode="4007", mode="use")
        assert r["ok"] and "Used 1 × Pasta (No tags)" in r["message"], r
        r = await c.post("/scan", barcode="4007", mode="use")
        assert grocy.amount(pasta.id) == 1
        assert grocy.amount(pasta.id, FRIDGE) == 1
        # Tagged products: the reader counts them, nothing consumed.
        r = await c.post("/scan", barcode="4008", mode="use")
        assert r["ok"] and "uses RFID tags" in r["message"]
        assert grocy.amount(tea.id) == 2
        # Unknown barcodes aren't created or listed as "needs a product".
        r = await c.post("/scan", barcode="99999999", mode="use")
        assert "No product in Grocy" in r["message"]
        assert await rig.store.needs_product() == []
        await c.post("/scan", barcode="4007", mode="use")
        r = await c.post("/scan", barcode="4007", mode="use")
        assert not r["ok"] and "No Pasta in the pantry" in r["message"]
        assert grocy.amount(pasta.id, FRIDGE) == 1


async def test_unload_of_no_tags_product_adds_a_purchase(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    jam = grocy.add_product("Jam", ["4009"])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=jam.id, mode="none")
        r = await c.post("/scan", barcode="4009", mode="unload")
        assert r["ok"] and "No tags: nothing to tag" in r["message"], r
        await c.post("/scan", barcode="4009", mode="unload")
        assert grocy.amount(jam.id) == 2
        state = await c.state()
        assert state["just_bought"]["rows"] == []
        assert rig.store is not None
        assert await rig.store.allowance_units(rig.clock()) == {}


async def test_bulk_set_and_counted_sessions_refuse(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    a = grocy.add_product("Cocoa", ["4010"])
    b = grocy.add_product("Honey", ["4011"])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        r = await c.post("/product/tracking-bulk", product_ids=f"{a.id},{b.id}")
        assert r["ok"] and r["message"] == "2 products set to No tags"
        r = await c.post("/product/tracking-bulk", product_ids=f"{a.id}")
        assert r["message"] == "0 products set to No tags"
        r = await c.post("/product/tracking-bulk", product_ids="")
        assert not r["ok"]
        r = await c.post("/product/tracking", product_id=a.id, mode="maybe")
        assert not r["ok"]
    with pytest.raises(ValueError, match="No tags"):
        await rig.h.linking.start_counted(
            STATION, await rig.h.backend.product(a.id), "4010", 1
        )


# Kroger deliveries of No-tags products (0.4.6 review addition) ---------------

BEANS = "049000028911"


async def jb_rows(c: WebClient) -> list[dict[str, Any]]:
    return list((await c.state())["just_bought"]["rows"])


async def deliver(rig: Rig, ha: FakeHomeAssistant, n: int, **over: Any) -> None:
    """Fire one Kroger delivery and wait until Pantry Hub handled it."""
    before = len(await rig.store.received(include_done=True))  # type: ignore[union-attr]
    over.setdefault("received_at", iso(rig.clock()))
    await ha.fire_event("kroger_restock_received", item(barcode=BEANS, **over))
    await eventually(lambda: _count(rig, before + 1))
    for _ in range(5):
        await rig.idle()


async def _count(rig: Rig, n: int) -> bool:
    assert rig.store is not None
    rows = await rig.store.received(include_done=True)
    return len(rows) >= n and all(
        r.done_at is not None for r in rows if r.source == "kroger"
    )


async def test_no_tags_kroger_delivery_is_booked_with_undo_then_clears(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=beans.id, mode="none")
        await deliver(rig, ha, 1, item_id="k-1", quantity=3, price=0.89)
        # Booked as a purchase: product, quantity, Kroger's unit price, Pantry.
        assert grocy.amount(beans.id) == 3
        adds = [b for m, p, b in grocy.calls if m == "POST" and p.endswith("/add")]
        assert adds[-1]["amount"] == 3 and adds[-1]["price"] == 0.89
        assert adds[-1]["location_id"] == 1
        rows = await jb_rows(c)
        assert len(rows) == 1
        assert rows[0]["auto_text"] == "Added to Grocy (No tags)"
        assert rows[0]["undo"] is True and rows[0]["to_tag"] == 0
        assert (await c.state())["just_bought"]["to_tag"] == 0
        assert rig.store is not None
        assert await rig.store.allowance_units(clock()) == {}
        # Undo: Grocy's transaction undo, the row clears.
        r = await c.post("/bought/undo", row=rows[0]["id"])
        assert r["ok"] and "not added" in r["message"], r
        assert grocy.amount(beans.id) == 0
        assert await jb_rows(c) == []
        r = await c.post("/bought/undo", row=rows[0]["id"])
        assert not r["ok"]
        # Without Undo the row clears by itself after a day.
        await deliver(rig, ha, 2, item_id="k-2", quantity=1)
        assert grocy.amount(beans.id) == 1
        assert len(await jb_rows(c)) == 1
        clock.advance(24 * 3600 + 1)
        assert await jb_rows(c) == []
        assert grocy.amount(beans.id) == 1


async def test_unload_after_booked_delivery_counts_down_without_second_purchase(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy, clock: FakeClock
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    grocy.add_product("Coke", ["049000050103"])
    kroger = FakeKroger(ha)
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=beans.id, mode="none")
        order = kroger.untracked_order("ORD-1", 4, iso(clock()))
        await kroger.fire_untracked(order)
        await deliver(rig, ha, 1, item_id="k-1", quantity=2, order_ref="ORD-1")
        assert grocy.amount(beans.id) == 2
        await eventually(lambda: _untracked(c, 4))
        clock.advance(3600)  # unloading an hour after pickup
        for left in (3, 2):
            r = await c.post("/scan", barcode=BEANS, mode="unload")
            assert r["ok"] and "already added from your Kroger order" in r["message"]
            assert grocy.amount(beans.id) == 2  # no second purchase
            assert (await c.state())["just_bought"]["untracked"]["remaining"] == left
        # More units than were delivered: a purchase as usual.
        r = await c.post("/scan", barcode=BEANS, mode="unload")
        assert "nothing to tag" in r["message"]
        assert grocy.amount(beans.id) == 3
        # More than 6 h after pickup, scans of a new delivery book purchases.
        await deliver(rig, ha, 4, item_id="k-2", quantity=1, order_ref="ORD-2")
        assert grocy.amount(beans.id) == 4
        clock.advance(6 * 3600 + 1)
        r = await c.post("/scan", barcode=BEANS, mode="unload")
        assert "nothing to tag" in r["message"]
        assert grocy.amount(beans.id) == 5


async def _untracked(c: WebClient, remaining: int) -> bool:
    u = (await c.state())["just_bought"]["untracked"]
    return u is not None and u["remaining"] == remaining


async def test_shorted_delivery_is_not_booked(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=beans.id, mode="none")
        # Reported shorted before the delivery arrives: never booked.
        await ha.fire_event(
            "kroger_restock_order_update",
            {
                "order_number": "ORD-5",
                "status": "completed",
                "shorted": ["Kroger Black Beans"],
                "shorted_item_ids": {"Kroger Black Beans": "k-short"},
                "substitutions": [],
            },
        )
        await eventually(lambda: _meta(rig, "order_changes:ORD-5"))
        await deliver(rig, ha, 1, item_id="k-short", quantity=2, order_ref="ORD-5")
        assert grocy.amount(beans.id) == 0
        rows = await jb_rows(c)
        assert rows[0]["auto_text"] == "Not added: shorted" and not rows[0]["undo"]
        # Booked first, reported shorted afterwards: the purchase is undone.
        await deliver(rig, ha, 2, item_id="k-late", quantity=1, order_ref="ORD-6")
        assert grocy.amount(beans.id) == 1
        await ha.fire_event(
            "kroger_restock_order_update",
            {"order_number": "ORD-6", "shorted_item_ids": {"Beans": "k-late"}},
        )
        await eventually(lambda: grocy.amount(beans.id) == 0)
        texts = sorted(r["auto_text"] for r in await jb_rows(c))
        assert texts == ["Not added: shorted", "Not added: shorted"]


async def _meta(rig: Rig, key: str) -> bool:
    assert rig.store is not None
    return bool(await rig.store.get_meta(key))


async def test_substituted_delivery_is_not_booked(
    rig: Rig, ha: FakeHomeAssistant, grocy: FakeGrocy
) -> None:
    beans = grocy.add_product("Beans", [BEANS])
    await start(rig, ha)
    async with WebClient(rig.h) as c:
        await c.post("/product/tracking", product_id=beans.id, mode="none")
        await ha.fire_event(
            "kroger_restock_order_update",
            {
                "order_number": "ORD-8",
                "substitutions": ["Kroger Black Beans 15 oz → Bush's Black Beans"],
            },
        )
        await eventually(lambda: _meta(rig, "order_changes:ORD-8"))
        await deliver(rig, ha, 1, item_id="k-sub", quantity=2, order_ref="ORD-8")
        assert grocy.amount(beans.id) == 0
        rows = await jb_rows(c)
        assert rows[0]["auto_text"] == "Not added: substituted"
        # Another item of the same order that wasn't substituted is booked.
        await ha.fire_event(
            "kroger_restock_received",
            item(
                item_id="k-ok",
                barcode=BEANS,
                name="Beans other",
                quantity=1,
                order_ref="ORD-8",
                received_at=iso(rig.clock()),
            ),
        )
        await eventually(lambda: grocy.amount(beans.id) == 1)
