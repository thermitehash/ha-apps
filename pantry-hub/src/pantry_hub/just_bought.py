"""Just bought: Kroger Restock deliveries waiting to be tagged.

Kroger Restock fires ``kroger_restock_received`` when an order item arrives;
Pantry Hub subscribes over the Supervisor websocket and, on every
(re)connect and at start, catches up with ``kroger_restock.recent_received``
(the last 14 days). Rows are deduplicated on ``item_id`` + ``received_at``.

For each row the person either:

* **Tags them**: a counted link session starts on the linking station (one
  tag per tap, up to the untagged quantity). Tagged units reach Grocy stock
  only through the normal pantry arrival.
* **Not tagging**: the row goes; with "Add to Grocy stock" (default) the
  untagged units are booked as a Grocy purchase (quantity + price). If one of
  them is tagged within 7 days, its arrival is matched against that booking
  (see :mod:`pantry_hub.linking`), so nothing is counted twice.

Rows older than 14 days are shown under "Older"; rows are deleted after 30
days. Nothing is ever booked automatically.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection
from dataclasses import dataclass
from datetime import datetime
import json
import logging
import time
from typing import Any

from .barcodes import grocy_barcode, variants
from .grocy import GrocyClient, GrocyError, Product
from .ha_api import HomeAssistantApi, HomeAssistantApiError
from .pictures import DOMAIN, PictureService
from .products import ProductResolver
from .store import Link, Received, Store

_LOGGER = logging.getLogger(__name__)

EVENT_TYPE = "kroger_restock_received"
#: Kroger Restock (next release): order items it can't match, to unload by hand.
UNTRACKED_EVENT = "kroger_restock_untracked_items"
#: Kroger Restock: an order changed (shorted items, substitutions; from emails).
ORDER_UPDATE_EVENT = "kroger_restock_order_update"
#: A No-tags delivery booked automatically stays listed (with Undo) this long.
AUTO_SHOW_S = 24 * 3600.0
#: An Unload scan this soon after the delivery's pickup is one of its units.
UNLOAD_MATCH_S = 6 * 3600.0
AUTO_TEXT = {
    "booked": "Added to Grocy (No tags)",
    "shorted": "Not added: shorted",
    "substituted": "Not added: substituted",
}
#: An Unload scan of a tagged product counts against a delivery still in
#: Just bought this long after it arrived (the Just bought rows' own age)…
DELIVERY_OPEN_MATCH_S = 14 * 86400.0
#: …and against one already tagged / booked with Not tagging this long after.
DELIVERY_CLOSED_MATCH_S = 24 * 3600.0
#: Unload scans this long after pickup count down the untracked items.
UNTRACKED_WINDOW_S = 6 * 3600.0
RECENT_SERVICE = "recent_received"
OLDER_AFTER_S = 14 * 86400.0
PURGE_AFTER_S = 30 * 86400.0
MAX_QUANTITY = 99


class JustBoughtError(Exception):
    """An action on a row could not be done (message is for the person)."""


def _text(value: object, limit: int = 200) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()[:limit]
    if isinstance(value, int | float) and not isinstance(value, bool):
        return str(value)
    return None


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return None
    return None


def received_epoch(received_at: str, fallback: float) -> float:
    """``received_at`` (ISO 8601) → epoch seconds; ``fallback`` if unparsable."""
    try:
        parsed = datetime.fromisoformat(received_at.replace("Z", "+00:00"))
    except ValueError:
        return fallback
    if parsed.tzinfo is None:
        return fallback
    return parsed.timestamp()


@dataclass(frozen=True, slots=True)
class Item:
    """A validated ``kroger_restock_received`` payload."""

    item_id: str
    received_at: str
    #: Printed barcode with check digit: what Grocy stores and matches.
    barcode: str
    #: Kroger's 13-digit code without check digit (reference only).
    upc: str
    name: str
    quantity: int
    kroger_product_id: str | None
    brand: str | None
    size: str | None
    image_url: str | None
    price: float | None
    order_ref: str | None

    @classmethod
    def parse(cls, data: dict[str, Any]) -> Item | None:
        """Validate an event / catch-up entry (None if unusable)."""
        item_id = _text(data.get("item_id"), 100)
        received_at = _text(data.get("received_at"), 40)
        upc = _text(data.get("upc"), 64) or ""
        # Kroger's upc has no check digit, so Grocy wouldn't find it: use the
        # printed `barcode`, else rebuild the check digit from `upc`.
        barcode = grocy_barcode(_text(data.get("barcode"), 64), upc)
        quantity = _number(data.get("quantity_received"))
        if not item_id or not received_at or not barcode or quantity is None:
            return None
        qty = int(quantity)
        if qty < 1:
            return None
        return cls(
            item_id=item_id,
            received_at=received_at,
            barcode=barcode,
            upc=upc,
            name=_text(data.get("name")) or barcode,
            quantity=min(qty, MAX_QUANTITY),
            kroger_product_id=_text(data.get("product_id"), 64),
            brand=_text(data.get("brand")),
            size=_text(data.get("size"), 64),
            image_url=_text(data.get("image_url"), 2000),
            price=_number(data.get("price")),
            order_ref=_text(data.get("order_ref"), 100),
        )


StartFn = Callable[[str, Product, Received], Awaitable[None]]


class JustBought:
    """Stores Kroger deliveries and acts on them."""

    def __init__(
        self,
        store: Store,
        grocy: GrocyClient,
        ha: HomeAssistantApi | None,
        pictures: PictureService,
        *,
        location_id: int,
        clock: Callable[[], float] = time.time,
        on_change: Callable[[], None] | None = None,
    ) -> None:
        """Create."""
        self.store = store
        self.grocy = grocy
        self.ha = ha
        self.pictures = pictures
        self.location_id = location_id
        self.resolver = ProductResolver(grocy, pictures, location_id=location_id)
        self.clock = clock
        self.on_change = on_change
        #: Products set to "No tags": their rows never wait for tags (0.4.6).
        self.no_tags: Callable[[], Collection[int]] = lambda: ()
        #: "Don't tag fridge and freezer items" is on (0.4.8).
        self.cold_enabled: Callable[[], bool] = lambda: False
        #: Learn whether a product is kept cold (Kroger's temperature; 0.4.8).
        self.learn: Callable[[int, str], Awaitable[None]] | None = None
        #: Where an untagged unit of a product is booked (0.4.8).
        self.location_for: Callable[[int], int] = lambda _pid: location_id
        #: Best-before date for units booked now (0.4.8; None: Grocy decides).
        self.best_before: Callable[[int], Awaitable[str | None]] | None = None
        #: Whether ``kroger_restock.recent_received`` exists (None: not asked).
        self.available: bool | None = None

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    # Intake ----------------------------------------------------------------------

    async def on_event(self, data: dict[str, Any]) -> None:
        """Handle one ``kroger_restock_received`` event."""
        if self.available is not True:
            self.available = True  # an event proves the integration is there
        if await self.ingest(data):
            self._changed()

    async def ingest(self, data: dict[str, Any]) -> bool:
        """Store one item; False if invalid, a duplicate or already expired."""
        item = Item.parse(data)
        if item is None:
            _LOGGER.warning("Ignoring a malformed %s payload", EVENT_TYPE)
            return False
        now = self.clock()
        stored_at = min(received_epoch(item.received_at, now), now)
        if now - stored_at >= PURGE_AFTER_S:
            return False
        row_id = await self.store.add_received(
            item_id=item.item_id,
            received_at=item.received_at,
            upc=item.upc,
            barcode=item.barcode,
            name=item.name,
            quantity=item.quantity,
            now=stored_at,
            kroger_product_id=item.kroger_product_id,
            brand=item.brand,
            size=item.size,
            image_url=item.image_url,
            price=item.price,
            order_ref=item.order_ref,
        )
        if row_id is not None:
            _LOGGER.info("Just bought: %s ×%d", item.name, item.quantity)
            if self.no_tags() or self.cold_enabled():
                await self.match_products()
                await self.auto_book()
        return row_id is not None

    # No-tags deliveries (0.4.6) --------------------------------------------------

    async def _changes(self, order_ref: str | None) -> dict[str, list[str]]:
        if not order_ref:
            return {}
        raw = await self.store.get_meta(f"order_changes:{order_ref}")
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _held_back(row: Received, changes: dict[str, list[str]]) -> str | None:
        """Return "shorted" or "substituted" when Kroger Restock reported it so."""
        if row.item_id in (changes.get("shorted_ids") or []):
            return "shorted"
        name = row.name.casefold().strip()
        if name and any(
            name in str(s).casefold() for s in changes.get("substitutions") or []
        ):
            return "substituted"
        return None

    async def auto_book(self) -> int:
        """Book open Kroger rows of No-tags products in Grocy (no tag will confirm).

        Shorted or substituted items (when Kroger Restock reported them) are
        held back instead. Returns how many rows were booked.
        """
        if self.learn is not None:
            for row in await self.store.received():
                if (
                    row.source == "kroger"
                    and row.grocy_product_id is not None
                    and row.auto_state is None
                ):
                    await self.learn(row.grocy_product_id, row.grocy_barcode)
        skip = set(self.no_tags())
        booked = 0
        for row in await self.store.received():
            if (
                row.source != "kroger"
                or row.grocy_product_id is None
                or row.grocy_product_id not in skip
                or row.auto_state is not None
            ):
                continue
            now = self.clock()
            held = self._held_back(row, await self._changes(row.order_ref))
            if held is not None:
                await self.store.set_received_auto(row.id, held, now=now)
                _LOGGER.info("Kroger %s %s: not added to Grocy", held, row.name)
                continue
            units = await self.store.close_received(row.id, now)
            if units == 0:
                continue
            try:
                tid = await self.grocy.purchase(
                    row.grocy_product_id,
                    units,
                    location_id=self.location_for(row.grocy_product_id),
                    price=row.price,
                    note=(
                        "Pantry Hub: Kroger delivery "
                        f"{row.order_ref or row.item_id} (No tags)"
                    ),
                    best_before=await self._best_before(row.grocy_product_id),
                )
            except GrocyError as err:
                await self.store.reopen_received(row.id)
                _LOGGER.warning("Couldn't add %s to Grocy: %s", row.name, err)
                return booked
            await self.store.set_received_auto(row.id, "booked", now=now, tid=tid)
            _LOGGER.info(
                "Kroger delivery %d × %s added to Grocy (No tags)", units, row.name
            )
            booked += 1
        if booked:
            self._changed()
        return booked

    async def undo_auto(self, row_id: int) -> str:
        """Undo an automatic No-tags booking (Grocy undoes its transaction)."""
        row = await self.store.get_received(row_id)
        if row is None or row.auto_state != "booked":
            raise JustBoughtError("That delivery isn't booked any more")
        if not row.auto_tid:
            raise JustBoughtError("Grocy didn't return a transaction to undo")
        try:
            await self.grocy.undo_transaction(row.auto_tid)
        except GrocyError as err:
            raise JustBoughtError(f"Grocy can't undo it: {err}") from err
        await self.store.set_received_auto(row.id, "undone", now=self.clock())
        self._changed()
        return f"Undone: {row.name} not added to Grocy"

    async def on_order_update(self, data: dict[str, Any]) -> None:
        """``kroger_restock_order_update``: remember shorted items and substitutions.

        A booked No-tags delivery that turns out shorted or substituted is
        undone; one not booked yet is held back.
        """
        order = _text(data.get("order_number"), 100)
        if not order:
            return
        ids = data.get("shorted_item_ids")
        shorted = [str(v) for v in ids.values()] if isinstance(ids, dict) else []
        subs_raw = data.get("substitutions")
        subs = [str(s)[:300] for s in subs_raw] if isinstance(subs_raw, list) else []
        if not shorted and not subs:
            return
        changes = await self._changes(order)
        changes["shorted_ids"] = sorted({*changes.get("shorted_ids", []), *shorted})
        changes["substitutions"] = [
            *changes.get("substitutions", []),
            *(s for s in subs if s not in changes.get("substitutions", [])),
        ]
        await self.store.set_meta(f"order_changes:{order}", json.dumps(changes))
        for row in await self.store.received(include_done=True):
            if row.source != "kroger" or row.order_ref != order:
                continue
            held = self._held_back(row, changes)
            if held is None or row.auto_state not in ("booked",):
                continue
            if row.auto_tid:
                try:
                    await self.grocy.undo_transaction(row.auto_tid)
                except GrocyError as err:
                    _LOGGER.warning(
                        "Kroger %s %s: couldn't undo its Grocy purchase: %s",
                        held,
                        row.name,
                        err,
                    )
                    continue
            await self.store.set_received_auto(row.id, held, now=self.clock())
            _LOGGER.info("Kroger %s %s: its Grocy purchase was undone", held, row.name)
        await self.auto_book()
        self._changed()

    async def claim_unload(self, product_id: int, now: float) -> Received | None:
        """Count an Unload scan against a No-tags delivery (no second purchase)."""
        return await self.store.claim_unload(product_id, now - UNLOAD_MATCH_S)

    async def claim_delivery(
        self, product_id: int, barcode: str, now: float
    ) -> Received | None:
        """Count an Unload scan of a tagged product against its Kroger delivery."""
        return await self.store.claim_delivery(
            product_id,
            barcode,
            open_since=now - DELIVERY_OPEN_MATCH_S,
            closed_since=now - DELIVERY_CLOSED_MATCH_S,
        )

    async def match_products(self) -> int:
        """Find the Grocy product of open rows that don't know it yet (no create).

        Run when products are set to No tags, so their rows leave "Waiting
        for tags" right away. Returns how many rows were matched.
        """
        matched = 0
        for row in await self.store.received():
            if row.grocy_product_id is not None:
                continue
            try:
                product = await self.resolver.find(row.grocy_barcode)
            except GrocyError:
                return matched
            if product is not None:
                await self.store.set_received_product(row.id, product.id)
                matched += 1
        return matched

    async def catch_up(self) -> int:
        """Fetch ``kroger_restock.recent_received``; return how many rows were new."""
        if self.ha is None:
            self.available = False
            return 0
        found = await self.ha.has_service(DOMAIN, RECENT_SERVICE)
        if found != self.available:
            self.available = found
            self._changed()
        if not found:
            return 0
        try:
            response = await self.ha.call(DOMAIN, RECENT_SERVICE, {})
        except HomeAssistantApiError as err:
            _LOGGER.warning("Just bought catch-up failed: %s", err)
            return 0
        items = response.get("items")
        if items is None:
            items = response.get("received")
        new = 0
        for entry in items if isinstance(items, list) else []:
            if isinstance(entry, dict) and await self.ingest(entry):
                new += 1
        # v0.17.3+: orders with untracked items (absent before: skipped).
        orders = response.get("untracked_orders")
        added = 0
        for order in orders if isinstance(orders, list) else []:
            if isinstance(order, dict) and await self._add_untracked(order):
                added += 1
        if new:
            _LOGGER.info("Just bought: caught up %d item(s)", new)
        if new or added:
            self._changed()
        return new

    async def housekeeping(self) -> int:
        """Delete rows older than 30 days."""
        n = await self.store.purge_received(self.clock() - PURGE_AFTER_S)
        if n:
            self._changed()
        return n

    # Untracked items (Kroger Restock v0.17.3+) ----------------------------------
    #
    # Event `kroger_restock_untracked_items` {order_ref, untracked_count,
    # pickup_window, received_at, config_entry_id}: once per order, at pickup,
    # only when untracked_count > 0. Catch-up: `untracked_orders` in
    # kroger_restock.recent_received. The count is a net difference (items
    # removed in the Kroger app can hide ones added there), so the page says
    # "about N"; the countdown stops at 0 and further scans are still taken.
    # Older Kroger Restock versions send neither: nothing is shown.

    async def on_untracked(self, data: dict[str, Any]) -> None:
        """Handle ``kroger_restock_untracked_items`` (one order)."""
        if await self._add_untracked(data):
            self._changed()

    async def _add_untracked(self, data: dict[str, Any]) -> bool:
        """Remember one order's untracked count; False if invalid or known."""
        order_ref = _text(data.get("order_ref"), 100)
        count = _number(data.get("untracked_count"))
        received = _text(data.get("received_at"), 40)
        if not order_ref or count is None or count < 1:
            return False
        now = self.clock()
        orders = await self._orders()
        if order_ref in orders:
            return False  # the event and the catch-up both report it: once
        at = min(received_epoch(received, now), now) if received else now
        orders[order_ref] = {
            "count": int(count),
            "at": at,
            "pickup_window": _text(data.get("pickup_window"), 100),
        }
        # Keep the last few orders only.
        for old in sorted(orders, key=lambda o: orders[o]["at"])[:-10]:
            del orders[old]
        await self.store.set_meta("untracked_orders", json.dumps(orders))
        _LOGGER.info(
            "Kroger order %s: about %d item(s) to unload by hand", order_ref, int(count)
        )
        await self._find_sensor(order_ref)
        return True

    async def _orders(self) -> dict[str, dict[str, Any]]:
        raw = await self.store.get_meta("untracked_orders")
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    async def _find_sensor(self, order_ref: str) -> None:
        """Find Kroger Restock's "untracked items in last order" sensor.

        Not hard-coded (``sensor.<store>_untracked_items_in_last_order``):
        the sensor whose ``order_ref`` attribute is this order. Its
        ``item_count`` / ``tracked_units`` are shown with the prompt.
        """
        if self.ha is None:
            return
        try:
            states = await self.ha.states()
        except HomeAssistantApiError as err:
            _LOGGER.debug("Couldn't read Home Assistant states: %s", err)
            return
        for st in states:
            entity = st.get("entity_id")
            attrs = st.get("attributes") or {}
            if (
                isinstance(entity, str)
                and entity.startswith("sensor.")
                and entity.endswith("_untracked_items_in_last_order")
                and attrs.get("order_ref") == order_ref
            ):
                await self.store.set_meta("untracked_sensor", entity)
                return

    async def _active_order(self, now: float) -> tuple[str, dict[str, Any]] | None:
        """Return the newest order picked up within the last 6 hours, if any."""
        best: tuple[str, dict[str, Any]] | None = None
        for ref, order in (await self._orders()).items():
            at = float(order.get("at", 0))
            if at <= now <= at + UNTRACKED_WINDOW_S and (
                best is None or at > float(best[1]["at"])
            ):
                best = (ref, order)
        return best

    async def unload_order(self, now: float, barcode: str) -> str | None:
        """Order an Unload scan belongs to (its untracked items), if any.

        A scan of a product that Kroger Restock tracked in that order (a
        Just bought row with the same order_ref, also when checked off by
        hand) isn't one of the untracked items: no order, no countdown.
        """
        active = await self._active_order(now)
        if active is None:
            return None
        ref = active[0]
        forms = set(variants(barcode))
        for row in await self.store.received(include_done=True):
            if (
                row.source == "kroger"
                and row.order_ref == ref
                and forms & set(variants(row.grocy_barcode))
            ):
                return None
        return ref

    async def note_unload(self, now: float) -> None:
        """Refresh the page after an Unload scan (the countdown reads the rows)."""
        self._changed()

    async def untracked(self) -> dict[str, Any] | None:
        """Return the prompt for the active order while items are left (about N)."""
        now = self.clock()
        active = await self._active_order(now)
        if active is None:
            return None
        ref, order = active
        scanned = await self.store.unload_scans(ref)
        remaining = max(int(order["count"]) - scanned, 0)
        if remaining == 0:
            return None
        out: dict[str, Any] = {
            "order_ref": ref,
            "count": int(order["count"]),
            "scanned": scanned,
            "remaining": remaining,
            "until": float(order["at"]) + UNTRACKED_WINDOW_S,
            "pickup_window": order.get("pickup_window"),
            "item_count": None,
            "tracked_units": None,
        }
        sensor = await self.store.get_meta("untracked_sensor")
        if sensor and self.ha is not None:
            try:
                st = await self.ha.state(sensor)
            except HomeAssistantApiError:
                st = None
            attrs = (st or {}).get("attributes") or {}
            if attrs.get("order_ref") == ref:
                out["item_count"] = attrs.get("item_count")
                out["tracked_units"] = attrs.get("tracked_units")
        return out

    # Rows ----------------------------------------------------------------------

    async def rows(self) -> list[dict[str, Any]]:
        """Open rows for the web UI, newest first."""
        now = self.clock()
        out = []
        skip = set(self.no_tags())
        for r in await self.store.received(include_done=True):
            if r.auto_state in AUTO_TEXT and now - (r.auto_at or 0) < AUTO_SHOW_S:
                out.append(
                    {
                        "id": r.id,
                        "name": r.name,
                        "brand": r.brand,
                        "size": r.size,
                        "quantity": r.quantity,
                        "tagged": 0,
                        "to_tag": 0,
                        "price": r.price,
                        "received_at": r.received_at,
                        "product_id": r.grocy_product_id,
                        "source": r.source,
                        "older": False,
                        "auto": r.auto_state,
                        "auto_text": AUTO_TEXT[r.auto_state],
                        "undo": r.auto_state == "booked" and bool(r.auto_tid),
                    }
                )
                continue
            if r.done_at is not None:
                continue
            if r.grocy_product_id is not None and r.grocy_product_id in skip:
                continue  # No tags: booked automatically / added by Unload
            out.append(
                {
                    "id": r.id,
                    "name": r.name,
                    "brand": r.brand,
                    "size": r.size,
                    "quantity": r.quantity,
                    "tagged": r.tagged,
                    "to_tag": r.to_tag,
                    "price": r.price,
                    "received_at": r.received_at,
                    "product_id": r.grocy_product_id,
                    "source": r.source,
                    "unloaded": r.unload_matched,
                    "older": now - r.stored_at >= OLDER_AFTER_S,
                    "auto": None,
                }
            )
        return out

    async def _row(self, row_id: int) -> Received:
        row = await self.store.get_received(row_id)
        if row is None or row.done_at is not None:
            raise JustBoughtError("That item is no longer in Just bought")
        return row

    async def product_for(self, row: Received) -> Product:
        """Grocy product for a row: by barcode, else created from the lookup."""
        if row.grocy_product_id is not None:
            try:
                return await self.grocy.product(row.grocy_product_id)
            except GrocyError:
                pass  # deleted in Grocy: look it up again
        try:
            product = await self.resolver.find(row.grocy_barcode)
            if product is None:
                product = await self._create(row)
        except GrocyError as err:
            raise JustBoughtError(f"Grocy: {err}") from err
        await self.store.set_received_product(row.id, product.id)
        return product

    async def _create(self, row: Received) -> Product:
        barcode = row.grocy_barcode  # printed form, with check digit
        info = (
            await self.resolver.kroger_info(barcode)
            if self.pictures.blocked() is None
            else None
        )
        return await self.resolver.create(
            barcode, name=row.name, brand=row.brand, size=row.size, info=info
        )

    async def tag(self, row_id: int, start: StartFn) -> Product:
        """Tag them: resolve the product and start a counted session."""
        row = await self._row(row_id)
        if row.to_tag < 1:
            raise JustBoughtError("Every unit is already tagged")
        product = await self.product_for(row)
        row = await self._row(row_id)
        await start(row.grocy_barcode, product, row)
        return product

    async def tagged_one(self, row_id: int, link: Link) -> None:
        """Count a unit of this row linked by its counted session."""
        await self.store.add_received_tagged(row_id, self.clock())
        self._changed()

    async def _best_before(self, product_id: int) -> str | None:
        if self.best_before is None:
            return None
        return await self.best_before(product_id)

    async def not_tagging(self, row_id: int, *, add_stock: bool) -> str:
        """Not tagging: remove the row; optionally book the units in Grocy."""
        row = await self._row(row_id)
        units = row.to_tag
        if not add_stock or units == 0:
            await self.store.close_received(row.id, self.clock())
            self._changed()
            return f"Removed {row.name}"
        product = await self.product_for(row)
        # Close first so a double click books once; reopen if Grocy refuses.
        units = await self.store.close_received(row.id, self.clock())
        if units == 0:
            raise JustBoughtError("That item is no longer in Just bought")
        try:
            await self.grocy.purchase(
                product.id,
                units,
                location_id=self.location_for(product.id),
                price=row.price,
                note=(
                    "Pantry Hub: unloaded groceries"
                    if row.source == "unload"
                    else f"Pantry Hub: Kroger delivery {row.order_ref or row.item_id}"
                ),
                best_before=await self._best_before(product.id),
            )
        except GrocyError as err:
            await self.store.reopen_received(row.id)
            raise JustBoughtError(f"Grocy refused the purchase: {err}") from err
        await self.store.add_allowance(product.id, units, self.clock(), "not_tagging")
        _LOGGER.info(
            "Booked %d × %s in Grocy without tags (matched if tagged within 7 days)",
            units,
            product.name,
        )
        self._changed()
        return f"Added {units} × {product.name} to Grocy stock"
