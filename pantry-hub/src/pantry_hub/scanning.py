"""Unload and Stock-take: barcode scanning at home, outside Kroger Restock.

**Unload** (groceries bought in the Kroger app, in a store, elsewhere): each
scan finds or creates the Grocy product (:class:`~.products.ProductResolver`)
and adds 1 to that barcode's open Just bought row (source ``unload``). The
rows then work like Kroger rows: Tag them / Not tagging. Nothing goes to the
Kroger cart (``kroger_restock.scan_upc`` is never called).

**Stock-take** (what's already in the pantry): each scan counts one unit of a
product; quantities can be typed in the web UI. **Finish** builds a review
(product, counted, tags present, Grocy's pantry amount, difference); **Apply**
either sets Grocy to the counts with an inventory correction or adds the
missing units as purchases. Products not counted are left alone unless
"Products I didn't scan are gone" is ticked. After applying, each row offers
**Tag N** (a counted link session); the counted units are remembered as
booked, so a tag linked within 7 days doesn't add them again on its first
arrival read (the Not-tagging rule).

Tagged units belong to RFID presence: a stock-take counts the *untagged*
units; a product's target is ``counted + tags present in the pantry``.

Sessions are started from the web UI or the linking station (triple-click:
Unload, long-press: Stock-take) and end after 3 minutes without a scan or
when stopped. MQTT (prefix ``pantry_hub/linking/<station>/``)::

    scan        ← {"barcode": "...", "mode": "unload"|"stocktake", "ts": ...}
    mode_state  ← {"mode": "kroger"|"link"|"unload"|"stocktake"}
    mode        → {"mode": "unload"|"stocktake"|"off"}
    result      → {"status": "added"|"counted"|"unknown_barcode"|"error", ...}
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import json
import logging
import time
from typing import Any, Literal

from .barcodes import digits
from .grocy import GrocyClient, GrocyError, Product
from .products import ProductResolver
from .store import Store

_LOGGER = logging.getLogger(__name__)

Mode = Literal["unload", "stocktake", "use"]
#: Modes the linking station has (and reports over MQTT).
STATION_MODES: tuple[Mode, ...] = ("unload", "stocktake")
#: "use" (0.4.6) is web-only: each scan consumes one No-tags unit.
MODES: tuple[Mode, ...] = ("unload", "stocktake", "use")
USE_NOTE = "Pantry Hub: used"
#: A session ends after this long without a scan.
IDLE_S = 180.0
STOCKTAKE_NOTE = "Pantry Hub stock-take"


class ScanError(Exception):
    """A scan or stock-take action can't be done (message for the person)."""


@dataclass(slots=True)
class ScanResult:
    """Answer to one scan (MQTT ``result`` and the web UI toast)."""

    status: Literal["added", "counted", "used", "tracked", "unknown_barcode", "error"]
    message: str
    product: str = ""
    barcode: str = ""
    mode: str = ""
    quantity: int = 0
    #: Grocy product (0.4.8: the web UI offers a best-by date for it).
    product_id: int | None = None

    def payload(self) -> dict[str, Any]:
        """JSON-able dict for the station."""
        return {
            "product_id": self.product_id,
            "status": self.status,
            "product": self.product,
            "message": self.message,
            "barcode": self.barcode,
            "mode": self.mode,
            "quantity": self.quantity,
        }


@dataclass(slots=True)
class Session:
    """The running Unload / Stock-take session."""

    mode: Mode
    source: str  # "web" or a station id
    started: float  # wall clock
    last: float  # loop time of the last scan / start
    station: str | None = None
    scans: int = 0

    def as_dict(self) -> dict[str, Any]:
        """For ``/api/state``."""
        return {
            "mode": self.mode,
            "source": self.source,
            "station": self.station,
            "started": self.started,
            "scans": self.scans,
        }


@dataclass(slots=True)
class ReviewRow:
    """One product in the stock-take review."""

    product_id: int
    name: str
    counted: int
    tags: int  # linked tags present in the pantry now
    grocy: float  # Grocy's amount at the pantry location
    scanned: bool  # counted in this stock-take (else: only in Grocy)
    tagged_after: int = 0
    applied: str | None = None  # what Apply did ("set", "purchase", "gone", None)
    #: Lowering: units Apply couldn't remove because the pantry had fewer.
    shortfall: float = 0.0
    #: Units Grocy shows in other locations (never touched by Apply).
    elsewhere: float = 0.0

    @property
    def target(self) -> int:
        """Units that should be in the pantry: counted untagged + tags."""
        return self.counted + self.tags

    @property
    def difference(self) -> float:
        """Target minus Grocy (positive: Grocy is missing units)."""
        return self.target - self.grocy

    def as_dict(self) -> dict[str, Any]:
        """For ``/api/state``."""
        return {
            "product_id": self.product_id,
            "name": self.name,
            "counted": self.counted,
            "tags": self.tags,
            "target": self.target,
            "grocy": self.grocy,
            "difference": self.difference,
            "scanned": self.scanned,
            "applied": self.applied,
            "tagged_after": self.tagged_after,
            "to_tag": max(self.counted - self.tagged_after, 0),
            "shortfall": self.shortfall,
            "elsewhere": self.elsewhere,
        }


@dataclass(slots=True)
class StockTakeState:
    """Persisted (meta ``stocktake``): phase + the review once finished."""

    phase: Literal["", "counting", "review", "applied"] = ""
    started: float | None = None
    how: str | None = None
    gone: bool = False
    review: list[ReviewRow] = field(default_factory=list)

    def dump(self) -> str:
        """JSON for the meta table."""
        return json.dumps(
            {
                "phase": self.phase,
                "started": self.started,
                "how": self.how,
                "gone": self.gone,
                "review": [
                    {
                        "product_id": r.product_id,
                        "name": r.name,
                        "counted": r.counted,
                        "tags": r.tags,
                        "grocy": r.grocy,
                        "scanned": r.scanned,
                        "tagged_after": r.tagged_after,
                        "applied": r.applied,
                        "shortfall": r.shortfall,
                        "elsewhere": r.elsewhere,
                    }
                    for r in self.review
                ],
            }
        )

    @classmethod
    def load(cls, raw: str | None) -> StockTakeState:
        """From the meta table (empty state if missing or unreadable)."""
        if not raw:
            return cls()
        try:
            data = json.loads(raw)
            return cls(
                phase=data.get("phase", ""),
                started=data.get("started"),
                how=data.get("how"),
                gone=bool(data.get("gone")),
                review=[ReviewRow(**r) for r in data.get("review", [])],
            )
        except TypeError, ValueError:
            return cls()


PublishFn = Callable[[str, dict[str, Any]], Awaitable[None]]
TagsFn = Callable[[], Awaitable[dict[int, int]]]


def clean_barcode(raw: object) -> str | None:
    """Return a scanned code as digits (4–32), else None."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        raw = str(raw)
    if not isinstance(raw, str):
        return None
    code = digits(raw)
    return code if 4 <= len(code) <= 32 else None


class ScanManager:
    """Unload / Stock-take sessions, scans and the stock-take review."""

    def __init__(
        self,
        store: Store,
        grocy: GrocyClient,
        resolver: ProductResolver,
        *,
        location_id: int,
        tags_present: TagsFn,
        publish_mode: PublishFn | None = None,
        on_unload: Callable[[float], Awaitable[None]] | None = None,
        unload_order: Callable[[float, str], Awaitable[str | None]] | None = None,
        on_change: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.time,
        idle_s: float = IDLE_S,
        is_no_tags: Callable[[int], bool] | None = None,
        claim_kroger: Callable[[int, float], Awaitable[Any]] | None = None,
        claim_delivery: Callable[[int, str, float], Awaitable[Any]] | None = None,
        location_for: Callable[[int], int] | None = None,
        learn: Callable[[int, str], Awaitable[None]] | None = None,
        best_before: Callable[[int], Awaitable[str | None]] | None = None,
    ) -> None:
        """Create.

        ``tags_present()`` → linked tags in the pantry per Grocy product.
        ``publish_mode(station, payload)`` → MQTT ``mode`` command.
        ``on_unload(now)`` → an Unload scan was booked (untracked countdown).
        """
        self.store = store
        self.grocy = grocy
        self.resolver = resolver
        self.location_id = location_id
        self.tags_present = tags_present
        self.publish_mode = publish_mode
        self.on_unload = on_unload
        self.unload_order = unload_order
        self.on_change = on_change
        self.clock = clock
        self.idle_s = idle_s
        #: Products set to "No tags" (0.4.6).
        self.is_no_tags = is_no_tags or (lambda _pid: False)
        #: A No-tags unit from a Kroger delivery booked automatically (0.4.6).
        self.claim_kroger = claim_kroger
        #: A unit of a tagged product already in a Kroger delivery (0.4.8).
        self.claim_delivery = claim_delivery
        #: Where a product's untagged units are booked (0.4.8: its fridge or
        #: freezer when it skips tags for that reason; else the pantry).
        self.location_for = location_for or (lambda _pid: location_id)
        #: Ask Kroger whether a product is kept cold before deciding (0.4.8).
        self.learn = learn
        #: Best-before date for a unit booked now (0.4.8: chosen while
        #: unloading, else the product's default; never "today").
        self.best_before = best_before
        self.session: Session | None = None
        self.stocktake = StockTakeState()
        #: Station a web-started session is sent to (the station used last).
        self.default_station: Callable[[], str | None] = lambda: None
        self.last_result: ScanResult | None = None

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    @staticmethod
    def _now_loop() -> float:
        return asyncio.get_running_loop().time()

    async def load(self) -> None:
        """Restore the stock-take after a restart."""
        self.stocktake = StockTakeState.load(await self.store.get_meta("stocktake"))

    async def _save(self) -> None:
        await self.store.set_meta("stocktake", self.stocktake.dump())

    # Sessions ------------------------------------------------------------------

    async def start(
        self, mode: Mode, *, source: str = "web", station: str | None = None
    ) -> Session:
        """Start (or switch to) a session; tell the station when the web started it."""
        if mode not in MODES:
            raise ScanError(f"unknown mode {mode!r}")
        old = self.session
        if mode not in STATION_MODES:
            station = None  # Use is phone/web only; the station stays as it is
        elif source == "web":
            station = station or self.default_station()
        self.session = Session(
            mode=mode,
            source=source,
            started=self.clock(),
            last=self._now_loop(),
            station=station,
        )
        if mode == "stocktake" and self.stocktake.phase != "counting":
            await self.begin_stocktake()
        if source == "web" and station and self.publish_mode is not None:
            await self.publish_mode(station, {"mode": mode})
        if old is not None and old.station and old.station != station:
            await self._tell_off(old)
        _LOGGER.info("%s started (%s)", mode.capitalize(), source)
        self._changed()
        return self.session

    async def stop(self, reason: str = "stopped", *, tell_station: bool = True) -> None:
        """End the session (station back to Kroger mode)."""
        session, self.session = self.session, None
        if session is None:
            return
        if tell_station:
            await self._tell_off(session)
        _LOGGER.info(
            "%s ended (%s, %d scans)", session.mode.capitalize(), reason, session.scans
        )
        self._changed()

    async def _tell_off(self, session: Session) -> None:
        if session.station and self.publish_mode is not None:
            await self.publish_mode(session.station, {"mode": "off"})

    async def check_idle(self) -> None:
        """End a session idle for :attr:`idle_s` (called from the hub's timer)."""
        s = self.session
        if s is not None and self._now_loop() - s.last >= self.idle_s:
            await self.stop("3 minutes without a scan")

    async def on_station_mode(self, station: str, payload: bytes) -> None:
        """Follow a mode change made at the station (clicks, long-press, idle)."""
        try:
            data = json.loads(payload)
        except UnicodeDecodeError, ValueError:
            return
        mode = data.get("mode") if isinstance(data, dict) else None
        if mode in STATION_MODES:
            if self.session is None or self.session.mode != mode:
                await self.start(mode, source=station, station=station)
            else:
                self.session.station = station
        elif self.session is not None and self.session.station == station:
            await self.stop(
                f"station {station} left {self.session.mode}", tell_station=False
            )

    # Scans -----------------------------------------------------------------------

    async def scan(
        self, raw: object, mode: str | None, *, source: str = "web"
    ) -> ScanResult:
        """Handle one Unload / Stock-take scan."""
        mode = mode or (self.session.mode if self.session else "unload")
        if mode not in MODES:
            return ScanResult("error", f"Unknown scan mode {mode!r}")
        barcode = clean_barcode(raw)
        if barcode is None:
            return ScanResult("error", "That isn't a product barcode", mode=mode)
        s = self.session
        if s is None or s.mode != mode:
            station = None if source == "web" else source
            s = await self.start(mode, source=source, station=station)
        s.last = self._now_loop()
        s.scans += 1
        try:
            product = (
                await self.resolver.find(barcode)
                if mode == "use"
                else await self.resolver.find_or_create(barcode)
            )
        except GrocyError as err:
            result = ScanResult("error", f"Grocy: {err}", barcode=barcode, mode=mode)
            self.last_result = result
            return result
        if product is None and mode == "use":
            result = ScanResult(
                "unknown_barcode",
                f"No product in Grocy for {barcode}",
                barcode=barcode,
                mode=mode,
            )
        elif product is None:
            await self.store.add_needs_product(barcode, source, self.clock(), mode)
            verb = "added" if mode == "unload" else "counted"
            result = ScanResult(
                "unknown_barcode",
                f"New barcode {barcode}: say what it is and it's {verb}",
                barcode=barcode,
                mode=mode,
            )
        elif mode == "unload":
            result = await self._unload(product, barcode)
        elif mode == "use":
            result = await self._use(product, barcode)
        else:
            result = await self._count(product, barcode)
        self.last_result = result
        self._changed()
        return result

    async def _use(self, product: Product, barcode: str) -> ScanResult:
        """Use: one No-tags unit leaves the pantry (tagged items: the reader)."""
        if not self.is_no_tags(product.id):
            return ScanResult(
                "tracked",
                f"{product.name} uses RFID tags: the reader counts it when it leaves",
                product=product.name,
                barcode=barcode,
                mode="use",
            )
        try:
            entries = await self.grocy.entries(product.id)
            pantry = sum(e.amount for e in entries if e.location_id == self.location_id)
            if pantry <= 0:
                return ScanResult(
                    "error",
                    f"No {product.name} in the pantry (No tags)",
                    product=product.name,
                    barcode=barcode,
                    mode="use",
                )
            await self.grocy.consume_amount(
                product.id, 1, location_id=self.location_id, note=USE_NOTE
            )
        except GrocyError as err:
            return ScanResult("error", f"Grocy: {err}", barcode=barcode, mode="use")
        return ScanResult(
            "used",
            f"Used 1 × {product.name} (No tags) — {pantry - 1:g} left",
            product=product.name,
            barcode=barcode,
            mode="use",
            quantity=1,
        )

    async def _unload_no_tags(self, product: Product, barcode: str) -> ScanResult:
        """Unload of a No-tags product: a purchase now; nothing to tag."""
        now = self.clock()
        claimed = (
            await self.claim_kroger(product.id, now)
            if self.claim_kroger is not None
            else None
        )
        if claimed is not None:
            # Already booked from the Kroger order: count it down, no purchase.
            await self.store.add_unload_scan(
                barcode=barcode,
                product_id=product.id,
                name=product.name,
                now=now,
                order_ref=claimed.order_ref,
                closed=True,
            )
            if self.on_unload is not None:
                await self.on_unload(now)
            return ScanResult(
                "added",
                f"{product.name}: already added from your Kroger order (No tags)",
                product=product.name,
                product_id=product.id,
                barcode=barcode,
                mode="unload",
                quantity=1,
            )
        order = (
            await self.unload_order(now, barcode)
            if self.unload_order is not None
            else None
        )
        try:
            await self.grocy.purchase(
                product.id,
                1,
                location_id=self.location_for(product.id),
                price=None,
                note="Pantry Hub: unloaded groceries (No tags)",
                best_before=await self._best_before(product.id),
            )
        except GrocyError as err:
            return ScanResult("error", f"Grocy: {err}", barcode=barcode, mode="unload")
        # A closed row: the untracked countdown counts it; Just bought hides it.
        await self.store.add_unload_scan(
            barcode=barcode,
            product_id=product.id,
            name=product.name,
            now=now,
            order_ref=order,
            closed=True,
        )
        if self.on_unload is not None:
            await self.on_unload(now)
        return ScanResult(
            "added",
            f"Added 1 × {product.name} (No tags: nothing to tag)",
            product=product.name,
            product_id=product.id,
            barcode=barcode,
            mode="unload",
            quantity=1,
        )

    async def _unload(self, product: Product, barcode: str) -> ScanResult:
        if self.learn is not None:
            await self.learn(product.id, barcode)
        if self.is_no_tags(product.id):
            return await self._unload_no_tags(product, barcode)
        now = self.clock()
        delivery = (
            await self.claim_delivery(product.id, barcode, now)
            if self.claim_delivery is not None
            else None
        )
        if delivery is not None:
            # A unit of a Kroger delivery already in Just bought (or already
            # tagged / booked with Not tagging): no second row, no second
            # purchase. Only scans beyond the delivered quantity are new.
            await self._changed_unload(now)
            where = (
                "already in Just bought"
                if delivery.done_at is None
                else "already handled in Just bought"
            )
            return ScanResult(
                "added",
                f"{product.name}: on your Kroger order, {where} "
                f"({delivery.unload_matched} of {delivery.quantity} scanned)",
                product=product.name,
                product_id=product.id,
                barcode=barcode,
                mode="unload",
                quantity=delivery.unload_matched,
            )
        order = (
            await self.unload_order(now, barcode)
            if self.unload_order is not None
            else None
        )
        row = await self.store.add_unload_scan(
            barcode=barcode,
            product_id=product.id,
            name=product.name,
            now=now,
            order_ref=order,
        )
        if self.on_unload is not None:
            await self.on_unload(now)
        return ScanResult(
            "added",
            f"Just bought: {product.name} ×{row.quantity}",
            product=product.name,
            product_id=product.id,
            barcode=barcode,
            mode="unload",
            quantity=row.quantity,
        )

    async def _best_before(self, product_id: int) -> str | None:
        if self.best_before is None:
            return None
        return await self.best_before(product_id)

    async def _changed_unload(self, now: float) -> None:
        if self.on_unload is not None:
            await self.on_unload(now)

    async def book_pending(self, product: Product, barcode: str) -> ScanResult | None:
        """Book the Unload / Stock-take scans of a barcode that had no product.

        Called once the product exists (created from the "New barcode"
        prompt or found in Grocy): every scan waiting for it is handled as if
        the product had been known when it was scanned. None: nothing waited.
        """
        waiting = await self.store.get_needs_product(barcode)
        await self.store.remove_needs_product(barcode)
        if (
            waiting is None
            or waiting.pending < 1
            or waiting.mode
            not in (
                "unload",
                "stocktake",
            )
        ):
            self._changed()
            return None
        result: ScanResult | None = None
        for _ in range(min(waiting.pending, 99)):
            if waiting.mode == "unload":
                result = await self._unload(product, barcode)
            else:
                result = await self._count(product, barcode)
            if result.status == "error":
                break
        if result is not None and waiting.pending > 1 and result.status != "error":
            result.message = f"{waiting.pending} scans: {result.message}"
        self.last_result = result
        self._changed()
        return result

    async def _count(self, product: Product, barcode: str) -> ScanResult:
        if self.stocktake.phase != "counting":
            await self.begin_stocktake()
        n = await self.store.stocktake_add(
            product.id, product.name, barcode, self.clock()
        )
        result = ScanResult(
            "counted",
            f"Stock-take: {product.name} — {n} counted",
            product=product.name,
            barcode=barcode,
            mode="stocktake",
            quantity=n,
        )
        if self.is_no_tags(product.id):
            result.message += " (No tags)"
        return result

    # Stock-take ------------------------------------------------------------------

    async def begin_stocktake(self) -> None:
        """Start counting from zero (a finished or applied one is replaced)."""
        await self.store.stocktake_clear()
        self.stocktake = StockTakeState(phase="counting", started=self.clock())
        await self._save()
        self._changed()

    async def set_count(self, product_id: int, counted: int) -> None:
        """Typed quantity for a counted product."""
        if self.stocktake.phase != "counting":
            raise ScanError("No stock-take is being counted")
        if counted < 0 or counted > 999:
            raise ScanError("Enter a number from 0 to 999")
        if not await self.store.stocktake_set(product_id, counted, self.clock()):
            raise ScanError("Scan the product once first")
        self._changed()

    async def counts(self) -> list[dict[str, Any]]:
        """Return the counted products while counting."""
        return await self.store.stocktake_rows()

    async def _pantry_amounts(self) -> dict[int, float]:
        amounts: dict[int, float] = {}
        for e in await self.grocy.location_entries(self.location_id):
            amounts[e.product_id] = amounts.get(e.product_id, 0.0) + e.amount
        return amounts

    async def finish(self) -> list[ReviewRow]:
        """Build the review: counted products, plus products only Grocy has."""
        if self.stocktake.phase not in ("counting", "review"):
            raise ScanError("Start a stock-take first")
        try:
            pantry = await self._pantry_amounts()
        except GrocyError as err:
            raise ScanError(f"Grocy: {err}") from err
        tags = await self.tags_present()
        rows: list[ReviewRow] = []
        counted_ids: set[int] = set()
        for r in await self.store.stocktake_rows():
            pid = int(r["product_id"])
            counted_ids.add(pid)
            rows.append(
                ReviewRow(
                    product_id=pid,
                    name=str(r["product_name"]),
                    counted=int(r["scanned"]),
                    tags=tags.get(pid, 0),
                    grocy=pantry.get(pid, 0.0),
                    scanned=True,
                    tagged_after=int(r["tagged"]),
                )
            )
        names = await self._names([p for p in pantry if p not in counted_ids])
        for pid, amount in sorted(pantry.items()):
            # Every unit tagged and Grocy agrees: RFID owns it, skip it.
            if pid in counted_ids or amount <= 0 or amount == tags.get(pid, 0):
                continue
            rows.append(
                ReviewRow(
                    product_id=pid,
                    name=names.get(pid, f"Product #{pid}"),
                    counted=0,
                    tags=tags.get(pid, 0),
                    grocy=amount,
                    scanned=False,
                )
            )
        rows.sort(key=lambda r: (not r.scanned, r.name.casefold()))
        self.stocktake.phase = "review"
        self.stocktake.review = rows
        await self._save()
        await self.stop("finished")
        self._changed()
        return rows

    async def _names(self, ids: list[int]) -> dict[int, str]:
        names = {lk.product_id: lk.product_name for lk in await self.store.links()}
        for pid in ids:
            if pid not in names:
                try:
                    names[pid] = (await self.grocy.product(pid)).name
                except GrocyError:
                    continue
        return names

    async def apply(self, how: str, *, gone: bool = False) -> str:
        """Apply the review: ``set`` (inventory correction) or ``purchase``."""
        st = self.stocktake
        if st.phase != "review":
            raise ScanError("Finish the stock-take first")
        if how not in ("set", "purchase"):
            raise ScanError("Choose how to apply the counts")
        now = self.clock()
        changed = 0
        try:
            for row in st.review:
                if row.scanned:
                    if how == "set" and row.difference != 0:
                        await self._set_pantry(row)
                        row.applied = "set"
                        changed += 1
                    elif how == "purchase" and row.difference > 0:
                        await self.grocy.purchase(
                            row.product_id,
                            row.difference,
                            location_id=self.location_id,
                            price=None,
                            note=STOCKTAKE_NOTE,
                            best_before=await self._best_before(row.product_id),
                        )
                        row.applied = "purchase"
                        changed += 1
                    if row.counted:
                        # Counted units are in Grocy now: a tag linked to one
                        # of them within 7 days must not add it again.
                        await self.store.add_allowance(
                            row.product_id, row.counted, now, "stocktake"
                        )
                elif gone and row.grocy > row.target:
                    await self._set_pantry(row)
                    row.applied = "gone"
                    changed += 1
        except GrocyError as err:
            await self._save()
            raise ScanError(f"Grocy stopped the update: {err}") from err
        st.phase, st.how, st.gone = "applied", how, gone
        await self._save()
        self._changed()
        verb = "Set" if how == "set" else "Added purchases for"
        return f"{verb} {changed} product{'s' if changed != 1 else ''} in Grocy"

    async def _set_pantry(self, row: ReviewRow) -> None:
        """Make the *pantry* hold ``row.target``; other locations are never touched.

        Raising: an inventory correction (new total = total + missing; the
        added units go to the pantry). Lowering: consume from the pantry
        location explicitly (not spoiled); if the pantry holds less than the
        drop, only what's there, and the rest is reported on the row.
        """
        entries = await self.grocy.entries(row.product_id)
        total = sum(e.amount for e in entries)
        pantry = sum(e.amount for e in entries if e.location_id == self.location_id)
        row.elsewhere = total - pantry
        drop = row.grocy - row.target  # what the review promised to remove
        if drop < 0:
            missing = row.target - pantry
            if missing > 0:
                await self.grocy.inventory(
                    row.product_id,
                    total + missing,
                    location_id=self.location_id,
                    note=STOCKTAKE_NOTE,
                )
            return
        take = min(drop, pantry)
        if take > 0:
            await self.grocy.consume_amount(
                row.product_id, take, location_id=self.location_id, note=STOCKTAKE_NOTE
            )
        row.shortfall = drop - take

    def tag_count(self, product_id: int) -> int:
        """Units "Tag N" offers for a product (counted, not yet tagged)."""
        if self.is_no_tags(product_id):
            raise ScanError("That product is set to No tags")
        if self.stocktake.phase != "applied":
            raise ScanError("Apply the stock-take before tagging")
        for row in self.stocktake.review:
            if row.product_id == product_id and row.scanned:
                n = row.counted - row.tagged_after
                if n < 1:
                    raise ScanError("Every counted unit is tagged")
                return n
        raise ScanError("That product isn't in the stock-take")

    async def tagged_one(self, product_id: int) -> None:
        """Count one more unit of ``product_id`` linked by a Tag N session."""
        for row in self.stocktake.review:
            if row.product_id == product_id:
                row.tagged_after += 1
        await self.store.stocktake_tagged(product_id)
        await self._save()
        self._changed()

    async def close_stocktake(self) -> None:
        """Cancel (while counting / reviewing) or close (after applying)."""
        if self.session is not None and self.session.mode == "stocktake":
            await self.stop("stock-take closed")
        await self.store.stocktake_clear()
        self.stocktake = StockTakeState()
        await self._save()
        self._changed()

    async def state(self) -> dict[str, Any]:
        """For ``/api/state``."""
        st = self.stocktake
        return {
            "phase": st.phase,
            "started": st.started,
            "how": st.how,
            "gone": st.gone,
            "counts": await self.counts() if st.phase == "counting" else [],
            "review": [r.as_dict() for r in st.review],
        }
