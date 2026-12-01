"""SQLite persistence (``/data/pantry_hub.db``) via aiosqlite.

The hub owns only: EPC ↔ Grocy product links, tag presence, the Grocy
operation journal, unlinked tags and barcodes that need a Grocy product.
Grocy stays the source of truth for products and stock.

Every public method is one transaction. Arrival/departure bookkeeping and the
matching journal entry are written together, so a crash leaves either both or
neither (no double add, no lost add).
"""

from __future__ import annotations

import asyncio
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
import logging
from pathlib import Path
import secrets
import sqlite3
from typing import Any, Literal

import aiosqlite

from .barcodes import from_kroger_upc, variants

_LOGGER = logging.getLogger(__name__)

SCHEMA_VERSION = 7
#: Booked units (stock-take, Not tagging, Grocy-only stock) wait this long
#: for their tags.
ALLOWANCE_S = 7 * 86400.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS links (
    epc TEXT PRIMARY KEY,
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL,
    barcode TEXT,
    best_before TEXT,
    default_best_before_days INTEGER,
    station TEXT,
    linked_at REAL NOT NULL,
    skip_add_cycle INTEGER
);
CREATE TABLE IF NOT EXISTS presence (
    epc TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    cycle INTEGER NOT NULL DEFAULT 0,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dedupe_key TEXT NOT NULL UNIQUE,
    epc TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('add', 'consume')),
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL DEFAULT '',
    location_id INTEGER NOT NULL,
    best_before TEXT,
    add_op_id INTEGER REFERENCES ops(id),
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'done', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    maybe_sent INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    stock_entry_id TEXT,
    created_at REAL NOT NULL,
    done_at REAL,
    verify_at REAL,
    resolution TEXT
);
CREATE INDEX IF NOT EXISTS ops_status ON ops (status, id);
CREATE TABLE IF NOT EXISTS unlinked (
    epc TEXT PRIMARY KEY,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    arrivals INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS needs_product (
    barcode TEXT PRIMARY KEY,
    station TEXT,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL,
    scans INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS picture_misses (
    product_id INTEGER PRIMARY KEY,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS received (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    received_at TEXT NOT NULL,
    upc TEXT NOT NULL,
    barcode TEXT,
    source TEXT,
    kroger_product_id TEXT,
    name TEXT NOT NULL,
    brand TEXT,
    size TEXT,
    image_url TEXT,
    quantity INTEGER NOT NULL,
    price REAL,
    order_ref TEXT,
    stored_at REAL NOT NULL,
    grocy_product_id INTEGER,
    tagged INTEGER NOT NULL DEFAULT 0,
    done_at REAL,
    auto_state TEXT,
    auto_tid TEXT,
    auto_at REAL,
    unload_matched INTEGER,
    UNIQUE (item_id, received_at)
);
CREATE TABLE IF NOT EXISTS stocktake (
    product_id INTEGER PRIMARY KEY,
    product_name TEXT NOT NULL,
    barcode TEXT,
    scanned INTEGER NOT NULL DEFAULT 0,
    tagged INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS product_modes (
    product_id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL,
    product_name TEXT NOT NULL,
    changed_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS link_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    epc TEXT NOT NULL,
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL,
    linked_at REAL NOT NULL,
    unlinked_at REAL NOT NULL,
    reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tag_conflicts (
    epc TEXT PRIMARY KEY,
    product_id INTEGER NOT NULL,
    product_name TEXT NOT NULL,
    first_seen REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS allowances (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    units INTEGER NOT NULL,
    booked_at REAL NOT NULL,
    source TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS booked_credits (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL,
    units INTEGER NOT NULL,
    booked_at REAL NOT NULL
);
"""

#: Columns added after schema v1 (v0.1.0): table → (column, type).
_MIGRATIONS: dict[str, list[tuple[str, str]]] = {
    "ops": [("resolution", "TEXT")],
    # 0.4.2: the printed barcode (with check digit) next to Kroger's upc.
    "received": [
        ("barcode", "TEXT"),
        ("source", "TEXT"),
        # 0.4.6: a No-tags delivery booked automatically (or held back).
        ("auto_state", "TEXT"),
        ("auto_tid", "TEXT"),
        ("auto_at", "REAL"),
        ("unload_matched", "INTEGER"),
    ],
    # 0.4.4: 1 = linked, its first reader arrival not seen yet (NULL: seen,
    # or linked before 0.4.4).
    "links": [("skip_add_cycle", "INTEGER"), ("fresh", "INTEGER")],
    # 0.4.8: the scan mode an unknown barcode came from, and the Unload /
    # Stock-take units waiting for its product (booked once it's created).
    "needs_product": [("mode", "TEXT"), ("pending", "INTEGER")],
}

OpKind = Literal["add", "consume"]
#: Why a finished/failed op ended the way it did (None = plain success/failure):
#: in_stock (add skipped: Grocy already counted the unit), review (ambiguous
#: consume, needs a person), dismissed / consumed_manually (review resolved),
#: cancelled (item left before its queued add was replayed: add + consume
#: cancelled, net zero).
Resolution = Literal[
    "in_stock", "review", "dismissed", "consumed_manually", "cancelled"
]
OpStatus = Literal["pending", "done", "failed"]


@dataclass(frozen=True, slots=True)
class Link:
    """One EPC linked to a Grocy product."""

    epc: str
    product_id: int
    product_name: str
    linked_at: float
    barcode: str | None = None
    best_before: str | None = None
    default_best_before_days: int | None = None
    station: str | None = None
    #: Presence cycle whose add is skipped because Grocy already counts the
    #: unit ("already in stock"); later cycles behave normally.
    skip_add_cycle: int | None = None


@dataclass(frozen=True, slots=True)
class Op:
    """One journaled Grocy stock change."""

    id: int
    dedupe_key: str
    epc: str
    kind: OpKind
    product_id: int
    product_name: str
    location_id: int
    best_before: str | None
    add_op_id: int | None
    status: OpStatus
    attempts: int
    maybe_sent: bool
    last_error: str | None
    stock_entry_id: str | None
    created_at: float
    done_at: float | None
    resolution: str | None = None

    @property
    def cycle(self) -> int:
        """Presence cycle this op belongs to (from its dedupe key)."""
        return int(self.dedupe_key.split(":")[1])

    @property
    def needs_review(self) -> bool:
        """Failed ambiguous consume waiting for "consume now" / "dismiss"."""
        return self.status == "failed" and self.resolution == "review"


@dataclass(frozen=True, slots=True)
class PresenceRow:
    """Persisted presence for one EPC."""

    epc: str
    state: str
    cycle: int
    first_seen: float
    last_seen: float


@dataclass(frozen=True, slots=True)
class Unlinked:
    """A tag seen in the pantry that has no link."""

    epc: str
    first_seen: float
    last_seen: float
    arrivals: int


@dataclass(frozen=True, slots=True)
class NeedsProduct:
    """A scanned barcode that Grocy does not know."""

    barcode: str
    station: str | None
    first_seen: float
    last_seen: float
    scans: int
    #: "unload" / "stocktake" / "link" (None: before 0.4.8).
    mode: str | None = None
    #: Unload / Stock-take units booked once the product exists (0.4.8).
    pending: int = 0


@dataclass(frozen=True, slots=True)
class ArrivalResult:
    """What :meth:`Store.apply_arrival` did."""

    cycle: int
    link: Link | None
    add_op_id: int | None
    skipped_in_stock: bool = False
    #: The first arrival of a newly tagged unit used up one booked unit
    #: (stock-take, Not tagging, Grocy-only stock): nothing added.
    matched_booked: bool = False
    #: The tag is linked to a No-tags product: a conflict, nothing counted.
    conflict: bool = False


@dataclass(frozen=True, slots=True)
class DepartureResult:
    """What :meth:`Store.apply_departure` did."""

    cycle: int
    link: Link | None
    add_op: Op | None
    consume_op_id: int | None


def add_key(epc: str, cycle: int) -> str:
    """Journal dedupe key for the add of one arrival."""
    return f"{epc}:{cycle}:add"


def consume_key(epc: str, cycle: int) -> str:
    """Journal dedupe key for the consume of one departure."""
    return f"{epc}:{cycle}:consume"


def iso(ts: float) -> str:
    """Format a UNIX timestamp for display."""
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


_OP_COLS = (
    "id, dedupe_key, epc, kind, product_id, product_name, location_id, best_before, "
    "add_op_id, status, attempts, maybe_sent, last_error, stock_entry_id, "
    "created_at, done_at, resolution"
)
_LINK_COLS = (
    "epc, product_id, product_name, linked_at, barcode, best_before, "
    "default_best_before_days, station, skip_add_cycle"
)


def _op(row: sqlite3.Row) -> Op:
    return Op(
        id=row["id"],
        dedupe_key=row["dedupe_key"],
        epc=row["epc"],
        kind=row["kind"],
        product_id=row["product_id"],
        product_name=row["product_name"],
        location_id=row["location_id"],
        best_before=row["best_before"],
        add_op_id=row["add_op_id"],
        status=row["status"],
        attempts=row["attempts"],
        maybe_sent=bool(row["maybe_sent"]),
        last_error=row["last_error"],
        stock_entry_id=row["stock_entry_id"],
        created_at=row["created_at"],
        done_at=row["done_at"],
        resolution=row["resolution"],
    )


def _link(row: sqlite3.Row) -> Link:
    return Link(
        epc=row["epc"],
        product_id=row["product_id"],
        product_name=row["product_name"],
        linked_at=row["linked_at"],
        barcode=row["barcode"],
        best_before=row["best_before"],
        default_best_before_days=row["default_best_before_days"],
        station=row["station"],
        skip_add_cycle=row["skip_add_cycle"],
    )


@dataclass(frozen=True, slots=True)
class Received:
    """One Kroger Restock "received" item waiting to be tagged (Just bought)."""

    id: int
    item_id: str
    received_at: str
    #: Kroger's 13-digit code without the check digit ("" if not sent).
    upc: str
    kroger_product_id: str | None
    name: str
    brand: str | None
    size: str | None
    image_url: str | None
    quantity: int
    price: float | None
    order_ref: str | None
    stored_at: float
    grocy_product_id: int | None
    tagged: int
    done_at: float | None
    #: Printed barcode with check digit, as Grocy stores it (None in rows
    #: stored by 0.4.1: rebuilt from ``upc``).
    barcode: str | None = None
    #: "kroger" (delivery) or "unload" (scanned at home).
    source: str = "kroger"
    #: No-tags delivery (0.4.6): "booked", "undone", "shorted", "substituted".
    auto_state: str | None = None
    #: Grocy transaction id of the automatic purchase (for Undo).
    auto_tid: str | None = None
    auto_at: float | None = None
    #: Unload scans counted against this booked delivery (no second purchase).
    unload_matched: int = 0

    @property
    def grocy_barcode(self) -> str:
        """Barcode to match / create in Grocy (check digit included)."""
        return self.barcode or from_kroger_upc(self.upc) or self.upc

    @property
    def to_tag(self) -> int:
        """Units still without a tag."""
        return max(self.quantity - self.tagged, 0)


_RECEIVED_COLS = (
    "id, item_id, received_at, upc, kroger_product_id, name, brand, size, "
    "image_url, quantity, price, order_ref, stored_at, grocy_product_id, tagged, "
    "done_at, barcode, source, auto_state, auto_tid, auto_at, unload_matched"
)


def _received(row: sqlite3.Row) -> Received:
    return Received(
        id=int(row["id"]),
        item_id=row["item_id"],
        received_at=row["received_at"],
        upc=row["upc"],
        kroger_product_id=row["kroger_product_id"],
        name=row["name"],
        brand=row["brand"],
        size=row["size"],
        image_url=row["image_url"],
        quantity=int(row["quantity"]),
        price=row["price"],
        order_ref=row["order_ref"],
        stored_at=float(row["stored_at"]),
        grocy_product_id=row["grocy_product_id"],
        tagged=int(row["tagged"]),
        done_at=row["done_at"],
        barcode=row["barcode"],
        source=row["source"] or "kroger",
        auto_state=row["auto_state"],
        auto_tid=row["auto_tid"],
        auto_at=row["auto_at"],
        unload_matched=int(row["unload_matched"] or 0),
    )


def _needs(r: sqlite3.Row) -> NeedsProduct:
    return NeedsProduct(
        r["barcode"],
        r["station"],
        r["first_seen"],
        r["last_seen"],
        r["scans"],
        r["mode"],
        int(r["pending"] or 0),
    )


class Store:
    """Async wrapper around one SQLite connection."""

    def __init__(self, conn: aiosqlite.Connection) -> None:
        """Use :meth:`open`."""
        self._conn = conn
        self._lock = asyncio.Lock()

    @classmethod
    async def open(cls, path: Path | str) -> Store:
        """Open (creating if needed) the database at ``path``."""
        conn = await aiosqlite.connect(str(path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        store = cls(conn)
        await store._exec("PRAGMA journal_mode=WAL")
        await store._exec("PRAGMA synchronous=FULL")
        await store._exec("PRAGMA foreign_keys=ON")
        cur = await conn.executescript(_SCHEMA)
        await cur.close()
        await store._migrate()
        return store

    async def _migrate(self) -> None:
        """Bring a v0.1.0 (schema 1) database up to date; add-only, idempotent."""
        for table, columns in _MIGRATIONS.items():
            have = {r["name"] for r in await self._all(f"PRAGMA table_info({table})")}
            for name, kind in columns:
                if name not in have:
                    await self._exec(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        await self._migrate_credits()
        await self._exec(
            "INSERT INTO meta (key, value) VALUES ('schema_version', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (str(SCHEMA_VERSION),),
        )

    async def close(self) -> None:
        """Checkpoint and close (the connection is closed even if the checkpoint fails)."""
        async with self._lock:
            try:
                await self._exec("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error as err:
                # Committed data is already durable in the WAL (synchronous=FULL).
                _LOGGER.warning("SQLite checkpoint at shutdown failed: %s", err)
            finally:
                await self._conn.close()

    # Helpers -------------------------------------------------------------------

    async def _one(self, sql: str, args: Iterable[object] = ()) -> sqlite3.Row | None:
        async with self._conn.execute(sql, tuple(args)) as cur:
            row: sqlite3.Row | None = await cur.fetchone()
            return row

    async def _all(self, sql: str, args: Iterable[object] = ()) -> list[sqlite3.Row]:
        async with self._conn.execute(sql, tuple(args)) as cur:
            return list(await cur.fetchall())

    async def _exec(self, sql: str, args: Iterable[object] = ()) -> None:
        """Run a statement and close its cursor at once.

        A cursor left open keeps its statement active, which makes the
        shutdown checkpoint fail with "database table is locked".
        """
        cur = await self._conn.execute(sql, tuple(args))
        await cur.close()

    async def _exec_many(self, sql: str, rows: list[tuple[object, ...]]) -> None:
        cur = await self._conn.executemany(sql, rows)
        await cur.close()

    async def _begin(self) -> None:
        await self._exec("BEGIN IMMEDIATE")

    async def _commit(self) -> None:
        await self._exec("COMMIT")

    async def _rollback(self) -> None:
        await self._exec("ROLLBACK")

    async def _get_link(self, epc: str) -> Link | None:
        row = await self._one(f"SELECT {_LINK_COLS} FROM links WHERE epc = ?", (epc,))
        return None if row is None else _link(row)

    async def _get_op_by_key(self, key: str) -> Op | None:
        row = await self._one(
            f"SELECT {_OP_COLS} FROM ops WHERE dedupe_key = ?", (key,)
        )
        return None if row is None else _op(row)

    async def _insert_op(
        self,
        *,
        key: str,
        epc: str,
        kind: OpKind,
        product_id: int,
        product_name: str,
        location_id: int,
        best_before: str | None = None,
        add_op_id: int | None = None,
        now: float,
    ) -> int | None:
        cur = await self._conn.execute(
            "INSERT OR IGNORE INTO ops (dedupe_key, epc, kind, product_id, "
            "product_name, location_id, best_before, add_op_id, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                key,
                epc,
                kind,
                product_id,
                product_name,
                location_id,
                best_before,
                add_op_id,
                now,
            ),
        )
        inserted = cur.rowcount == 1
        op_id = cur.lastrowid
        await cur.close()
        return op_id if inserted else None

    # Presence + journal (atomic) ----------------------------------------------

    async def apply_arrival(
        self,
        epc: str,
        now: float,
        location_id: int,
        best_before: str | None = None,
        *,
        no_tags: Collection[int] = (),
    ) -> ArrivalResult:
        """Record an arrival; journal an add if the EPC is linked.

        A tag linked to a product in ``no_tags`` (tracking mode "No tags") is
        a conflict: recorded, never counted.
        """
        async with self._lock:
            await self._begin()
            try:
                await self._exec(
                    "INSERT INTO presence (epc, state, cycle, first_seen, last_seen) "
                    "VALUES (?, 'present', 1, ?, ?) ON CONFLICT(epc) DO UPDATE SET "
                    "state = 'present', cycle = cycle + 1, last_seen = excluded.last_seen",
                    (epc, now, now),
                )
                row = await self._one(
                    "SELECT cycle FROM presence WHERE epc = ?", (epc,)
                )
                cycle = 1 if row is None else int(row["cycle"])
                link = await self._get_link(epc)
                op_id: int | None = None
                skipped = matched = conflict = False
                if link is not None and link.product_id in no_tags:
                    await self._exec(
                        "INSERT INTO tag_conflicts (epc, product_id, product_name, "
                        "first_seen, last_seen) VALUES (?, ?, ?, ?, ?) "
                        "ON CONFLICT(epc) DO UPDATE SET last_seen = excluded.last_seen, "
                        "product_id = excluded.product_id, "
                        "product_name = excluded.product_name",
                        (epc, link.product_id, link.product_name, now, now),
                    )
                    conflict = True
                elif link is None:
                    await self._exec(
                        "INSERT INTO unlinked (epc, first_seen, last_seen) "
                        "VALUES (?, ?, ?) ON CONFLICT(epc) DO UPDATE SET "
                        "last_seen = excluded.last_seen, arrivals = arrivals + 1",
                        (epc, now, now),
                    )
                elif link.skip_add_cycle == cycle:
                    await self._clear_fresh(epc)
                    await self._insert_skipped_add(link, cycle, location_id, now)
                    skipped = True
                elif await self._first_arrival_uses_allowance(link, now):
                    await self._insert_skipped_add(link, cycle, location_id, now)
                    skipped = matched = True
                else:
                    op_id = await self._insert_op(
                        key=add_key(epc, cycle),
                        epc=epc,
                        kind="add",
                        product_id=link.product_id,
                        product_name=link.product_name,
                        location_id=location_id,
                        best_before=best_before,
                        now=now,
                    )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return ArrivalResult(
            cycle=cycle,
            link=link,
            add_op_id=op_id,
            skipped_in_stock=skipped,
            matched_booked=matched,
            conflict=conflict,
        )

    async def _clear_fresh(self, epc: str) -> None:
        await self._exec("UPDATE links SET fresh = NULL WHERE epc = ?", (epc,))

    async def _first_arrival_uses_allowance(self, link: Link, now: float) -> bool:
        """First arrival of a newly tagged unit: use one booked unit if any.

        Only a link's first arrival counts (later cycles add as usual). The
        caller is inside a transaction.
        """
        row = await self._one("SELECT fresh FROM links WHERE epc = ?", (link.epc,))
        if row is None or row["fresh"] != 1:
            return False
        await self._clear_fresh(link.epc)
        return await self._take_allowance(link.product_id, now)

    async def _take_allowance(self, product_id: int, now: float) -> bool:
        await self._exec(
            "DELETE FROM allowances WHERE booked_at < ? OR units <= 0",
            (now - ALLOWANCE_S,),
        )
        row = await self._one(
            "SELECT id FROM allowances WHERE product_id = ? ORDER BY booked_at LIMIT 1",
            (product_id,),
        )
        if row is None:
            return False
        await self._exec(
            "UPDATE allowances SET units = units - 1 WHERE id = ?", (row["id"],)
        )
        return True

    async def _insert_skipped_add(
        self, link: Link, cycle: int, location_id: int, now: float
    ) -> int | None:
        """Journal an add that is not sent: Grocy already counts this unit.

        It is recorded as done (resolution ``in_stock``), so the departure of
        this cycle still consumes one unit, at the location, by amount.
        """
        op_id = await self._insert_op(
            key=add_key(link.epc, cycle),
            epc=link.epc,
            kind="add",
            product_id=link.product_id,
            product_name=link.product_name,
            location_id=location_id,
            now=now,
        )
        if op_id is not None:
            await self._exec(
                "UPDATE ops SET status = 'done', resolution = 'in_stock', done_at = ? "
                "WHERE id = ?",
                (now, op_id),
            )
        return op_id

    async def apply_departure(
        self, epc: str, now: float, *, no_tags: Collection[int] = ()
    ) -> DepartureResult:
        """Record a departure; journal a consume if this cycle's add was journaled.

        Never for a product in ``no_tags``: its stock isn't the reader's.
        """
        async with self._lock:
            await self._begin()
            try:
                row = await self._one(
                    "SELECT cycle FROM presence WHERE epc = ?", (epc,)
                )
                cycle = 0 if row is None else int(row["cycle"])
                await self._exec(
                    "UPDATE presence SET state = 'departed' WHERE epc = ?", (epc,)
                )
                link = await self._get_link(epc)
                add_op = (
                    await self._get_op_by_key(add_key(epc, cycle)) if cycle else None
                )
                consume_id: int | None = None
                if (
                    add_op is not None
                    and add_op.status != "failed"
                    and add_op.product_id not in no_tags
                ):
                    consume_id = await self._insert_op(
                        key=consume_key(epc, cycle),
                        epc=epc,
                        kind="consume",
                        product_id=add_op.product_id,
                        product_name=add_op.product_name,
                        location_id=add_op.location_id,
                        add_op_id=add_op.id,
                        now=now,
                    )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return DepartureResult(
            cycle=cycle, link=link, add_op=add_op, consume_op_id=consume_id
        )

    async def create_link(
        self,
        link: Link,
        *,
        location_id: int,
        best_before: str | None = None,
        in_stock: bool = False,
    ) -> tuple[bool, int | None]:
        """Store ``link`` unless the EPC is already linked.

        Returns ``(created, add_op_id)``. If the EPC is already in the pantry
        (an arrival happened while unlinked), an add for that arrival is
        journaled now, once. ``in_stock``: Grocy already counts this unit, so
        the add of the current presence cycle (or the next arrival, if the tag
        is not in the pantry now) is skipped.
        """
        async with self._lock:
            await self._begin()
            try:
                if await self._get_link(link.epc) is not None:
                    await self._rollback()
                    return False, None
                link = await self._with_skip(link, in_stock)
                await self._write_link(link)
                op_id = await self._add_for_present(link, location_id, best_before)
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return True, op_id

    async def replace_link(
        self,
        link: Link,
        *,
        location_id: int,
        best_before: str | None = None,
        in_stock: bool = False,
    ) -> int | None:
        """Relink (web UI): overwrite any existing link for the EPC."""
        async with self._lock:
            await self._begin()
            try:
                link = await self._with_skip(link, in_stock)
                await self._write_link(link)
                op_id = await self._add_for_present(link, location_id, best_before)
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return op_id

    async def _with_skip(self, link: Link, in_stock: bool) -> Link:
        """Set ``skip_add_cycle`` for an "already in stock" link."""
        if not in_stock:
            return link
        row = await self._one(
            "SELECT state, cycle FROM presence WHERE epc = ?", (link.epc,)
        )
        cycle = 0 if row is None else int(row["cycle"])
        present = row is not None and row["state"] == "present" and cycle > 0
        return replace(link, skip_add_cycle=cycle if present else cycle + 1)

    async def _write_link(self, link: Link) -> None:
        await self._exec(
            f"INSERT OR REPLACE INTO links ({_LINK_COLS}, fresh) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1)",
            (
                link.epc,
                link.product_id,
                link.product_name,
                link.linked_at,
                link.barcode,
                link.best_before,
                link.default_best_before_days,
                link.station,
                link.skip_add_cycle,
            ),
        )
        await self._exec("DELETE FROM unlinked WHERE epc = ?", (link.epc,))

    async def _add_for_present(
        self, link: Link, location_id: int, best_before: str | None
    ) -> int | None:
        row = await self._one(
            "SELECT state, cycle FROM presence WHERE epc = ?", (link.epc,)
        )
        if row is None or row["state"] != "present" or not row["cycle"]:
            return None
        # The tag is already in the pantry: this is its first arrival.
        if link.skip_add_cycle == int(row["cycle"]) or (
            await self._first_arrival_uses_allowance(link, link.linked_at)
        ):
            await self._clear_fresh(link.epc)
            await self._insert_skipped_add(
                link, int(row["cycle"]), location_id, link.linked_at
            )
            return None
        await self._clear_fresh(link.epc)
        return await self._insert_op(
            key=add_key(link.epc, int(row["cycle"])),
            epc=link.epc,
            kind="add",
            product_id=link.product_id,
            product_name=link.product_name,
            location_id=location_id,
            best_before=best_before,
            now=link.linked_at,
        )

    # Meta ----------------------------------------------------------------------

    async def get_meta(self, key: str) -> str | None:
        """Return a stored setting (e.g. the reader's unique id)."""
        async with self._lock:
            row = await self._one("SELECT value FROM meta WHERE key = ?", (key,))
        return None if row is None else str(row["value"])

    async def set_meta(self, key: str, value: str) -> None:
        """Store a setting."""
        async with self._lock:
            await self._exec(
                "INSERT INTO meta (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    # Links ---------------------------------------------------------------------

    async def get_link(self, epc: str) -> Link | None:
        """Return the link for ``epc``, if any."""
        async with self._lock:
            return await self._get_link(epc)

    async def links(self) -> list[Link]:
        """Return every link, newest first."""
        async with self._lock:
            rows = await self._all(
                f"SELECT {_LINK_COLS} FROM links ORDER BY linked_at DESC, epc"
            )
        return [_link(r) for r in rows]

    async def delete_link(self, epc: str) -> bool:
        """Unlink ``epc``; return whether it was linked."""
        async with self._lock:
            cur = await self._conn.execute("DELETE FROM links WHERE epc = ?", (epc,))
            deleted = cur.rowcount == 1
            await cur.close()
            await self._exec("DELETE FROM tag_conflicts WHERE epc = ?", (epc,))
        return deleted

    # Tracking mode (RFID tags / No tags) ----------------------------------------

    async def product_modes(self) -> dict[int, dict[str, Any]]:
        """Products set to a mode other than the default (RFID tags)."""
        async with self._lock:
            rows = await self._all(
                "SELECT product_id, mode, product_name, changed_at FROM product_modes"
            )
        return {int(r["product_id"]): dict(r) for r in rows}

    async def set_no_tags(self, product_id: int, name: str, now: float) -> int:
        """Switch a product to "No tags" in one transaction; return tags unlinked.

        Its links move to ``link_history`` (reason ``no_tags``), its tag
        allowance and conflicts are cleared, and adds still queued for its
        tags are cancelled, so Grocy stock doesn't change.
        """
        async with self._lock:
            await self._begin()
            try:
                await self._exec(
                    "INSERT INTO product_modes (product_id, mode, product_name, "
                    "changed_at) VALUES (?, 'none', ?, ?) ON CONFLICT(product_id) "
                    "DO UPDATE SET mode = 'none', product_name = excluded.product_name, "
                    "changed_at = excluded.changed_at",
                    (product_id, name, now),
                )
                links = await self._all(
                    "SELECT epc, product_name, linked_at FROM links WHERE product_id = ?",
                    (product_id,),
                )
                for lk in links:
                    await self._exec(
                        "INSERT INTO link_history (epc, product_id, product_name, "
                        "linked_at, unlinked_at, reason) VALUES (?, ?, ?, ?, ?, 'no_tags')",
                        (
                            lk["epc"],
                            product_id,
                            lk["product_name"],
                            lk["linked_at"],
                            now,
                        ),
                    )
                await self._exec(
                    "DELETE FROM links WHERE product_id = ?", (product_id,)
                )
                await self._exec(
                    "DELETE FROM allowances WHERE product_id = ?", (product_id,)
                )
                await self._exec(
                    "DELETE FROM tag_conflicts WHERE product_id = ?", (product_id,)
                )
                await self._exec(
                    "UPDATE ops SET status = 'done', resolution = 'cancelled', "
                    "done_at = ? WHERE product_id = ? AND kind = 'add' "
                    "AND status = 'pending'",
                    (now, product_id),
                )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return len(links)

    async def set_rfid(self, product_id: int) -> bool:
        """Back to the default "RFID tags"; return whether it was "No tags"."""
        async with self._lock:
            cur = await self._conn.execute(
                "DELETE FROM product_modes WHERE product_id = ?", (product_id,)
            )
            changed = cur.rowcount == 1
            await cur.close()
            await self._exec(
                "DELETE FROM tag_conflicts WHERE product_id = ?", (product_id,)
            )
        return changed

    async def link_history(self, product_id: int | None = None) -> list[dict[str, Any]]:
        """Tags unlinked by a mode switch (newest first)."""
        where, args = (
            ("WHERE product_id = ?", (product_id,)) if product_id else ("", ())
        )
        async with self._lock:
            rows = await self._all(
                "SELECT epc, product_id, product_name, linked_at, unlinked_at, reason "
                f"FROM link_history {where} ORDER BY id DESC",
                args,
            )
        return [dict(r) for r in rows]

    async def tag_conflicts(self) -> list[dict[str, Any]]:
        """Tags read while linked to a No-tags product."""
        async with self._lock:
            rows = await self._all(
                "SELECT epc, product_id, product_name, first_seen, last_seen "
                "FROM tag_conflicts ORDER BY last_seen DESC"
            )
        return [dict(r) for r in rows]

    # Presence ------------------------------------------------------------------

    async def present_epcs(self) -> list[str]:
        """EPCs persisted as in the pantry (for the restart grace window)."""
        async with self._lock:
            rows = await self._all(
                "SELECT epc FROM presence WHERE state = 'present' ORDER BY epc"
            )
        return [r["epc"] for r in rows]

    async def presence_rows(self) -> list[PresenceRow]:
        """Return all persisted presence rows."""
        async with self._lock:
            rows = await self._all(
                "SELECT epc, state, cycle, first_seen, last_seen FROM presence"
            )
        return [
            PresenceRow(
                r["epc"], r["state"], r["cycle"], r["first_seen"], r["last_seen"]
            )
            for r in rows
        ]

    async def touch(self, last_seen: Mapping[str, float]) -> None:
        """Persist last-seen times (batched) for EPCs that have a presence row."""
        if not last_seen:
            return
        async with self._lock:
            await self._begin()
            try:
                await self._exec_many(
                    "UPDATE presence SET last_seen = MAX(last_seen, ?) WHERE epc = ?",
                    [(ts, epc) for epc, ts in last_seen.items()],
                )
                await self._exec_many(
                    "UPDATE unlinked SET last_seen = MAX(last_seen, ?) WHERE epc = ?",
                    [(ts, epc) for epc, ts in last_seen.items()],
                )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise

    # Journal -------------------------------------------------------------------

    async def next_pending(self) -> Op | None:
        """Oldest pending op (the queue replays strictly in order)."""
        async with self._lock:
            row = await self._one(
                f"SELECT {_OP_COLS} FROM ops WHERE status = 'pending' ORDER BY id LIMIT 1"
            )
        return None if row is None else _op(row)

    async def get_op(self, op_id: int) -> Op | None:
        """Return one op by id."""
        async with self._lock:
            row = await self._one(f"SELECT {_OP_COLS} FROM ops WHERE id = ?", (op_id,))
        return None if row is None else _op(row)

    async def ops(self, status: OpStatus | None = None, limit: int = 200) -> list[Op]:
        """Return ops, newest first."""
        async with self._lock:
            if status is None:
                rows = await self._all(
                    f"SELECT {_OP_COLS} FROM ops ORDER BY id DESC LIMIT ?", (limit,)
                )
            else:
                rows = await self._all(
                    f"SELECT {_OP_COLS} FROM ops WHERE status = ? ORDER BY id DESC LIMIT ?",
                    (status, limit),
                )
        return [_op(r) for r in rows]

    async def mark_sending(self, op_id: int) -> None:
        """Record that a request for ``op_id`` is about to be sent."""
        async with self._lock:
            await self._exec(
                "UPDATE ops SET attempts = attempts + 1, maybe_sent = 1 WHERE id = ?",
                (op_id,),
            )

    async def mark_retry(self, op_id: int, error: str, *, maybe_sent: bool) -> None:
        """Record a transient failure."""
        async with self._lock:
            await self._exec(
                "UPDATE ops SET last_error = ?, maybe_sent = ? WHERE id = ?",
                (error[:500], int(maybe_sent), op_id),
            )

    async def mark_done(
        self, op_id: int, now: float, stock_entry_id: str | None = None
    ) -> None:
        """Record success."""
        async with self._lock:
            await self._exec(
                "UPDATE ops SET status = 'done', done_at = ?, maybe_sent = 0, "
                "last_error = NULL, stock_entry_id = COALESCE(?, stock_entry_id) "
                "WHERE id = ?",
                (now, stock_entry_id, op_id),
            )

    async def mark_failed(self, op_id: int, error: str, now: float) -> None:
        """Record a permanent failure (kept for the UI; never silently dropped)."""
        async with self._lock:
            await self._exec(
                "UPDATE ops SET status = 'failed', last_error = ?, done_at = ? "
                "WHERE id = ?",
                (error[:500], now, op_id),
            )

    async def retry_failed(self, op_id: int) -> bool:
        """Put a failed op back in the queue (web UI)."""
        async with self._lock:
            cur = await self._conn.execute(
                "UPDATE ops SET status = 'pending', done_at = NULL "
                "WHERE id = ? AND status = 'failed' "
                "AND (resolution IS NULL OR resolution != 'review')",
                (op_id,),
            )
            changed = cur.rowcount == 1
            await cur.close()
        return changed

    async def counts(self) -> dict[str, int]:
        """Pending/failed op counts (``failed`` includes ``review``)."""
        async with self._lock:
            rows = await self._all(
                "SELECT status, COUNT(*) AS n FROM ops GROUP BY status"
            )
            extra = await self._one(
                "SELECT SUM(verify_at IS NOT NULL) AS verifying, "
                "SUM(status = 'failed' AND resolution = 'review') AS review FROM ops"
            )
        out = {"pending": 0, "done": 0, "failed": 0}
        for r in rows:
            out[r["status"]] = int(r["n"])
        out["verifying"] = int(extra["verifying"] or 0) if extra is not None else 0
        out["review"] = int(extra["review"] or 0) if extra is not None else 0
        return out

    async def mark_review(self, op_id: int, error: str, now: float) -> None:
        """Fail an ambiguous consume for a person to decide (never resent)."""
        async with self._lock:
            await self._exec(
                "UPDATE ops SET status = 'failed', resolution = 'review', "
                "last_error = ?, done_at = ? WHERE id = ?",
                (error[:500], now, op_id),
            )

    async def resolve_review(
        self,
        op_id: int,
        resolution: Literal["dismissed", "consumed_manually"],
        now: float,
    ) -> bool:
        """Close a review op (web UI "dismiss" / "consume now")."""
        async with self._lock:
            cur = await self._conn.execute(
                "UPDATE ops SET status = 'done', resolution = ?, done_at = ? "
                "WHERE id = ? AND status = 'failed' AND resolution = 'review'",
                (resolution, now, op_id),
            )
            changed = cur.rowcount == 1
            await cur.close()
        return changed

    async def presence(self, epc: str) -> PresenceRow | None:
        """Return the persisted presence of one EPC."""
        async with self._lock:
            r = await self._one(
                "SELECT epc, state, cycle, first_seen, last_seen FROM presence "
                "WHERE epc = ?",
                (epc,),
            )
        if r is None:
            return None
        return PresenceRow(
            r["epc"], r["state"], r["cycle"], r["first_seen"], r["last_seen"]
        )

    async def cancel_cycle(self, add_op: Op, now: float) -> int | None:
        """Cancel a queued add and its consume (item already left): net zero.

        Returns the id of the consume op that was cancelled, if any.
        """
        async with self._lock:
            await self._begin()
            try:
                await self._exec(
                    "UPDATE ops SET status = 'done', resolution = 'cancelled', "
                    "done_at = ?, maybe_sent = 0 WHERE id = ?",
                    (now, add_op.id),
                )
                consume = await self._get_op_by_key(
                    consume_key(add_op.epc, add_op.cycle)
                )
                cancelled: int | None = None
                if consume is not None and consume.status != "done":
                    await self._exec(
                        "UPDATE ops SET status = 'done', resolution = 'cancelled', "
                        "done_at = ? WHERE id = ?",
                        (now, consume.id),
                    )
                    cancelled = consume.id
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return cancelled

    async def schedule_verify(self, op_id: int, at: float) -> None:
        """Re-check Grocy for late duplicates of an ambiguous add at ``at``."""
        async with self._lock:
            await self._exec("UPDATE ops SET verify_at = ? WHERE id = ?", (at, op_id))

    async def next_verify(self) -> tuple[Op, float] | None:
        """Return the op whose duplicate check is due first, and its due time."""
        async with self._lock:
            row = await self._one(
                f"SELECT {_OP_COLS}, verify_at FROM ops "
                "WHERE verify_at IS NOT NULL ORDER BY verify_at LIMIT 1"
            )
        return None if row is None else (_op(row), float(row["verify_at"]))

    async def clear_verify(self, op_id: int) -> None:
        """Mark the duplicate check of ``op_id`` as finished."""
        async with self._lock:
            await self._exec("UPDATE ops SET verify_at = NULL WHERE id = ?", (op_id,))

    async def stocked_epcs(self) -> dict[int, list[str]]:
        """Per product: EPCs whose current arrival was added and not consumed."""
        async with self._lock:
            rows = await self._all(
                "SELECT p.epc, a.product_id FROM presence p "
                "JOIN ops a ON a.dedupe_key = p.epc || ':' || p.cycle || ':add' "
                "WHERE p.state = 'present' AND a.status = 'done'"
            )
        out: dict[int, list[str]] = {}
        for r in rows:
            out.setdefault(int(r["product_id"]), []).append(r["epc"])
        return out

    # Unlinked + needs product --------------------------------------------------

    async def unlinked(self) -> list[Unlinked]:
        """Return unlinked tags, most recently seen first."""
        async with self._lock:
            rows = await self._all(
                "SELECT epc, first_seen, last_seen, arrivals FROM unlinked "
                "ORDER BY last_seen DESC"
            )
        return [
            Unlinked(r["epc"], r["first_seen"], r["last_seen"], r["arrivals"])
            for r in rows
        ]

    async def forget_unlinked(self, epc: str) -> bool:
        """Remove ``epc`` from the unlinked list."""
        async with self._lock:
            cur = await self._conn.execute("DELETE FROM unlinked WHERE epc = ?", (epc,))
            deleted = cur.rowcount == 1
            await cur.close()
        return deleted

    async def add_needs_product(
        self, barcode: str, station: str, now: float, mode: str | None = None
    ) -> None:
        """Remember a barcode Grocy does not know.

        ``mode`` "unload" / "stocktake": one more unit to book for it once its
        product is created (``pending``); another mode leaves ``pending`` as is.
        """
        add = 1 if mode in ("unload", "stocktake") else 0
        async with self._lock:
            await self._exec(
                "INSERT INTO needs_product (barcode, station, first_seen, "
                "last_seen, mode, pending) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(barcode) DO UPDATE SET "
                "last_seen = excluded.last_seen, scans = scans + 1, "
                "station = excluded.station, mode = excluded.mode, "
                "pending = COALESCE(pending, 0) + excluded.pending",
                (barcode, station, now, now, mode, add),
            )

    async def get_needs_product(self, barcode: str) -> NeedsProduct | None:
        """One barcode waiting for a Grocy product, or None."""
        async with self._lock:
            r = await self._one(
                "SELECT barcode, station, first_seen, last_seen, scans, mode, "
                "pending FROM needs_product WHERE barcode = ?",
                (barcode,),
            )
        return None if r is None else _needs(r)

    async def needs_product(self) -> list[NeedsProduct]:
        """Return barcodes waiting for a Grocy product."""
        async with self._lock:
            rows = await self._all(
                "SELECT barcode, station, first_seen, last_seen, scans, mode, "
                "pending FROM needs_product ORDER BY last_seen DESC"
            )
        return [_needs(r) for r in rows]

    async def remove_needs_product(self, barcode: str) -> bool:
        """Drop a barcode from the needs-product list."""
        async with self._lock:
            cur = await self._conn.execute(
                "DELETE FROM needs_product WHERE barcode = ?", (barcode,)
            )
            deleted = cur.rowcount == 1
            await cur.close()
        return deleted

    # Product pictures ----------------------------------------------------------

    async def picture_miss(self, product_id: int) -> float | None:
        """When Kroger last had no picture for ``product_id`` (None: never)."""
        async with self._lock:
            row = await self._one(
                "SELECT at FROM picture_misses WHERE product_id = ?", (product_id,)
            )
        return None if row is None else float(row["at"])

    async def set_picture_miss(self, product_id: int, at: float | None) -> None:
        """Remember (``at``) or forget (None) a not-found picture lookup."""
        async with self._lock:
            if at is None:
                await self._exec(
                    "DELETE FROM picture_misses WHERE product_id = ?", (product_id,)
                )
            else:
                await self._exec(
                    "INSERT INTO picture_misses (product_id, at) VALUES (?, ?) "
                    "ON CONFLICT(product_id) DO UPDATE SET at = excluded.at",
                    (product_id, at),
                )

    async def linked_products(self) -> dict[int, str | None]:
        """Grocy products with a link → one barcode used to link them (or None)."""
        async with self._lock:
            rows = await self._all(
                "SELECT product_id, MAX(barcode) AS barcode FROM links "
                "GROUP BY product_id ORDER BY product_id"
            )
        return {int(r["product_id"]): r["barcode"] for r in rows}

    # Just bought ---------------------------------------------------------------

    async def add_received(
        self,
        *,
        item_id: str,
        received_at: str,
        upc: str,
        name: str,
        quantity: int,
        now: float,
        kroger_product_id: str | None = None,
        brand: str | None = None,
        size: str | None = None,
        image_url: str | None = None,
        price: float | None = None,
        order_ref: str | None = None,
        barcode: str | None = None,
    ) -> int | None:
        """Store a received item once per ``(item_id, received_at)``; its row id."""
        async with self._lock:
            cur = await self._conn.execute(
                "INSERT OR IGNORE INTO received (item_id, received_at, upc, "
                "kroger_product_id, name, brand, size, image_url, quantity, price, "
                "order_ref, stored_at, barcode) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    item_id,
                    received_at,
                    upc,
                    kroger_product_id,
                    name,
                    brand,
                    size,
                    image_url,
                    quantity,
                    price,
                    order_ref,
                    now,
                    barcode,
                ),
            )
            row_id = cur.lastrowid if cur.rowcount == 1 else None
            await cur.close()
        return row_id

    async def received(self, *, include_done: bool = False) -> list[Received]:
        """Received items, newest first (open ones only unless ``include_done``)."""
        where = "" if include_done else "WHERE done_at IS NULL"
        async with self._lock:
            rows = await self._all(
                f"SELECT {_RECEIVED_COLS} FROM received {where} "
                "ORDER BY received_at DESC, id DESC"
            )
        return [_received(r) for r in rows]

    async def get_received(self, row_id: int) -> Received | None:
        """One received item by row id."""
        async with self._lock:
            row = await self._one(
                f"SELECT {_RECEIVED_COLS} FROM received WHERE id = ?", (row_id,)
            )
        return None if row is None else _received(row)

    async def set_received_product(self, row_id: int, product_id: int) -> None:
        """Remember the Grocy product a received item maps to."""
        async with self._lock:
            await self._exec(
                "UPDATE received SET grocy_product_id = ? WHERE id = ?",
                (product_id, row_id),
            )

    async def add_received_tagged(self, row_id: int, now: float) -> Received | None:
        """Count one more tagged unit; close the row when all are tagged."""
        async with self._lock:
            await self._exec(
                "UPDATE received SET tagged = MIN(tagged + 1, quantity) WHERE id = ?",
                (row_id,),
            )
            await self._exec(
                "UPDATE received SET done_at = ? "
                "WHERE id = ? AND tagged >= quantity AND done_at IS NULL",
                (now, row_id),
            )
            row = await self._one(
                f"SELECT {_RECEIVED_COLS} FROM received WHERE id = ?", (row_id,)
            )
        return None if row is None else _received(row)

    async def close_received(self, row_id: int, now: float) -> int:
        """Close an open row ("Not tagging"); return its untagged units (0: not open)."""
        async with self._lock:
            await self._begin()
            try:
                row = await self._one(
                    "SELECT quantity, tagged, done_at FROM received WHERE id = ?",
                    (row_id,),
                )
                if row is None or row["done_at"] is not None:
                    await self._rollback()
                    return 0
                await self._exec(
                    "UPDATE received SET done_at = ? WHERE id = ?", (now, row_id)
                )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return max(int(row["quantity"]) - int(row["tagged"]), 0)

    async def add_allowance(
        self,
        product_id: int,
        units: int,
        at: float,
        source: str,
        *,
        top_up: bool = False,
    ) -> int:
        """Book ``units`` counted / booked without tags for a product.

        The first reader arrivals of that many newly tagged units add
        nothing (Grocy already counts them); more tags add stock as usual.
        Expires after :data:`ALLOWANCE_S`. ``top_up``: only raise the
        product's remaining allowance to ``units`` (Grocy-only stock, where
        pressing "Tag them" twice mustn't double it). Returns the remaining.
        """
        async with self._lock:
            if await self._one(
                "SELECT 1 FROM product_modes WHERE product_id = ? AND mode = 'none'",
                (product_id,),
            ):
                return 0  # a No-tags product never has a tag allowance
            have = await self._allowance(product_id, at)
            add = max(units - have, 0) if top_up else units
            if add > 0:
                await self._exec(
                    "INSERT INTO allowances (product_id, units, booked_at, source) "
                    "VALUES (?, ?, ?, ?)",
                    (product_id, add, at, source),
                )
            return have + max(add, 0)

    async def _allowance(self, product_id: int, now: float) -> int:
        row = await self._one(
            "SELECT COALESCE(SUM(units), 0) AS n FROM allowances "
            "WHERE product_id = ? AND units > 0 AND booked_at >= ?",
            (product_id, now - ALLOWANCE_S),
        )
        return int(row["n"]) if row else 0

    async def allowances(self, now: float) -> dict[int, dict[str, Any]]:
        """Remaining allowance per product: ``{units, sources, expires}``."""
        async with self._lock:
            rows = await self._all(
                "SELECT product_id, units, booked_at, source FROM allowances "
                "WHERE units > 0 AND booked_at >= ? ORDER BY booked_at",
                (now - ALLOWANCE_S,),
            )
        out: dict[int, dict[str, Any]] = {}
        for r in rows:
            pid = int(r["product_id"])
            entry = out.setdefault(pid, {"units": 0, "sources": [], "expires": None})
            entry["units"] += int(r["units"])
            if r["source"] not in entry["sources"]:
                entry["sources"].append(r["source"])
            expires = float(r["booked_at"]) + ALLOWANCE_S
            entry["expires"] = max(entry["expires"] or 0.0, expires)
        return out

    async def allowance_units(self, now: float) -> dict[int, int]:
        """Remaining allowance units per product (tests, logs)."""
        return {pid: a["units"] for pid, a in (await self.allowances(now)).items()}

    async def _migrate_credits(self) -> None:
        """0.4.3 booked windows → 0.4.4 allowances (same units and dates)."""
        rows = await self._all(
            "SELECT product_id, units, booked_at FROM booked_credits WHERE units > 0"
        )
        for r in rows:
            await self._exec(
                "INSERT INTO allowances (product_id, units, booked_at, source) "
                "VALUES (?, ?, ?, 'migrated')",
                (r["product_id"], r["units"], r["booked_at"]),
            )
        await self._exec("DELETE FROM booked_credits")
        if rows:
            _LOGGER.info(
                "Moved %d booked window(s) from 0.4.3 to tag allowances", len(rows)
            )

    async def set_received_auto(
        self,
        row_id: int,
        state: str,
        *,
        now: float,
        tid: str | None = None,
    ) -> None:
        """Record what happened to a No-tags delivery (closes the row)."""
        async with self._lock:
            await self._exec(
                "UPDATE received SET auto_state = ?, auto_tid = COALESCE(?, auto_tid), "
                "auto_at = ?, done_at = COALESCE(done_at, ?) WHERE id = ?",
                (state, tid, now, now, row_id),
            )

    async def claim_unload(self, product_id: int, since: float) -> Received | None:
        """Count one Unload scan against a booked No-tags delivery of a product.

        Only deliveries received at or after ``since`` with units left; the
        oldest first. None: nothing to count against (book a purchase).
        """
        async with self._lock:
            await self._begin()
            try:
                row = await self._one(
                    f"SELECT {_RECEIVED_COLS} FROM received WHERE COALESCE(source, 'kroger') = 'kroger' "
                    "AND grocy_product_id = ? AND auto_state = 'booked' "
                    "AND stored_at >= ? AND COALESCE(unload_matched, 0) < quantity "
                    "ORDER BY stored_at, id LIMIT 1",
                    (product_id, since),
                )
                if row is not None:
                    await self._exec(
                        "UPDATE received SET unload_matched = "
                        "COALESCE(unload_matched, 0) + 1 WHERE id = ?",
                        (int(row["id"]),),
                    )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return None if row is None else _received(row)

    async def claim_delivery(
        self,
        product_id: int,
        barcode: str,
        *,
        open_since: float,
        closed_since: float,
    ) -> Received | None:
        """Count one Unload scan against a Kroger delivery of a tagged product.

        The delivery is the same product (Grocy id, or the barcode in any of
        its forms) with units not counted yet: open (still in Just bought)
        and stored at or after ``open_since``, or already handled (tagged /
        Not tagging) and stored at or after ``closed_since``. Shorted,
        substituted and undone deliveries never match. The oldest first.
        None: nothing to count against (the scan is a new unit).
        """
        forms = set(variants(barcode))
        async with self._lock:
            await self._begin()
            try:
                rows = await self._all(
                    f"SELECT {_RECEIVED_COLS} FROM received "
                    "WHERE COALESCE(source, 'kroger') = 'kroger' "
                    "AND auto_state IS NULL AND stored_at >= ? "
                    "AND COALESCE(unload_matched, 0) < quantity "
                    "ORDER BY stored_at, id",
                    (min(open_since, closed_since),),
                )
                found: Received | None = None
                for raw in rows:
                    row = _received(raw)
                    since = open_since if row.done_at is None else closed_since
                    if row.stored_at < since:
                        continue
                    same = row.grocy_product_id == product_id or bool(
                        forms & set(variants(row.grocy_barcode))
                    )
                    if same:
                        found = row
                        break
                if found is not None:
                    await self._exec(
                        "UPDATE received SET unload_matched = "
                        "COALESCE(unload_matched, 0) + 1, "
                        "grocy_product_id = COALESCE(grocy_product_id, ?) "
                        "WHERE id = ?",
                        (product_id, found.id),
                    )
                    found = replace(found, unload_matched=found.unload_matched + 1)
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        return found

    async def reopen_received(self, row_id: int) -> None:
        """Undo :meth:`close_received` without credit (the Grocy booking failed)."""
        async with self._lock:
            await self._exec(
                "UPDATE received SET done_at = NULL WHERE id = ?", (row_id,)
            )

    async def purge_received(self, before: float) -> int:
        """Delete received rows stored before ``before``; return how many."""
        async with self._lock:
            cur = await self._conn.execute(
                "DELETE FROM received WHERE stored_at < ?", (before,)
            )
            n = cur.rowcount
            await cur.close()
        return n

    async def add_unload_scan(
        self,
        *,
        barcode: str,
        product_id: int,
        name: str,
        now: float,
        order_ref: str | None = None,
        closed: bool = False,
    ) -> Received:
        """One Unload scan: +1 on the open unload row for ``barcode``, or a new row.

        ``closed``: a row of its own, already done (a No-tags product, booked
        at once; kept so the untracked countdown counts it).

        ``order_ref``: the Kroger order whose untracked items this scan is
        part of (rows of different orders aren't merged).
        """
        async with self._lock:
            await self._begin()
            try:
                row = (
                    None
                    if closed
                    else await self._one(
                        "SELECT id FROM received WHERE source = 'unload' "
                        "AND barcode = ? AND order_ref IS ? AND done_at IS NULL "
                        "ORDER BY id DESC LIMIT 1",
                        (barcode, order_ref),
                    )
                )
                if row is not None:
                    row_id = int(row["id"])
                    await self._exec(
                        "UPDATE received SET quantity = MIN(quantity + 1, 99), "
                        "grocy_product_id = ? WHERE id = ?",
                        (product_id, row_id),
                    )
                else:
                    cur = await self._conn.execute(
                        "INSERT INTO received (item_id, received_at, upc, barcode, "
                        "source, name, quantity, stored_at, grocy_product_id, "
                        "order_ref, done_at) "
                        "VALUES (?, ?, '', ?, 'unload', ?, 1, ?, ?, ?, ?)",
                        (
                            f"unload:{barcode}:{now:.3f}"
                            + (f":{secrets.token_hex(4)}" if closed else ""),
                            iso(now),
                            barcode,
                            name,
                            now,
                            product_id,
                            order_ref,
                            now if closed else None,
                        ),
                    )
                    row_id = int(cur.lastrowid or 0)
                    await cur.close()
                got = await self._one(
                    f"SELECT {_RECEIVED_COLS} FROM received WHERE id = ?", (row_id,)
                )
                await self._commit()
            except BaseException:
                await self._rollback()
                raise
        assert got is not None
        return _received(got)

    async def unload_scans(self, order_ref: str) -> int:
        """Unload scans tied to a Kroger order (its untracked items)."""
        async with self._lock:
            row = await self._one(
                "SELECT COALESCE(SUM(quantity), 0) AS n FROM received "
                "WHERE source = 'unload' AND order_ref = ?",
                (order_ref,),
            )
        return int(row["n"]) if row else 0

    # Stock-take ----------------------------------------------------------------

    async def stocktake_clear(self) -> None:
        """Forget the stock-take counts."""
        async with self._lock:
            await self._exec("DELETE FROM stocktake")

    async def stocktake_add(
        self, product_id: int, name: str, barcode: str | None, now: float, n: int = 1
    ) -> int:
        """Count ``n`` more units of a product; return its new count."""
        async with self._lock:
            await self._exec(
                "INSERT INTO stocktake (product_id, product_name, barcode, scanned, "
                "updated_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT(product_id) DO UPDATE "
                "SET scanned = MAX(scanned + excluded.scanned, 0), "
                "updated_at = excluded.updated_at",
                (product_id, name, barcode, n, now),
            )
            row = await self._one(
                "SELECT scanned FROM stocktake WHERE product_id = ?", (product_id,)
            )
        return int(row["scanned"]) if row else 0

    async def stocktake_set(self, product_id: int, scanned: int, now: float) -> bool:
        """Set a product's counted units (typed in the web UI)."""
        async with self._lock:
            cur = await self._conn.execute(
                "UPDATE stocktake SET scanned = ?, updated_at = ? WHERE product_id = ?",
                (max(scanned, 0), now, product_id),
            )
            ok = cur.rowcount == 1
            await cur.close()
        return ok

    async def stocktake_tagged(self, product_id: int) -> None:
        """One counted unit of this product got a tag."""
        async with self._lock:
            await self._exec(
                "UPDATE stocktake SET tagged = tagged + 1 WHERE product_id = ?",
                (product_id,),
            )

    async def stocktake_rows(self) -> list[dict[str, Any]]:
        """Return the counted products, by name."""
        async with self._lock:
            rows = await self._all(
                "SELECT product_id, product_name, barcode, scanned, tagged "
                "FROM stocktake ORDER BY product_name COLLATE NOCASE"
            )
        return [dict(r) for r in rows]
