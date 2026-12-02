"""Fridge and freezer items: never tagged (0.4.8 setting, off by default).

With **Don't tag fridge and freezer items** on, a product counts as a fridge
or freezer item when

1. its Grocy default location is one of the *cold locations* (picked in
   Settings; by default every Grocy location marked "is a freezer" or named
   like fridge / refrigerator / freezer / cooler / chest), or
2. Kroger says it's kept cold (``temperature`` "Refrigerated" / "Frozen" from
   ``kroger_restock.lookup_product``, Kroger Restock 0.18.4+), remembered per
   product.

Such a product is treated like a "No tags" product without being set to it:
Kroger deliveries are added to Grocy straight away, Unload adds a purchase,
and nothing waits for tags. Its units are booked at its own cold location
(case 1), or at the first fridge / freezer location (case 2), never the
pantry. Products set to No tags by hand, the reader and linked tags are not
changed; a fridge item can still be tagged by hand.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import json
import logging
import re
import time
from typing import Any

from .grocy import GrocyClient, GrocyError
from .store import Store

_LOGGER = logging.getLogger(__name__)

META_ENABLED = "cold_skip_tags"
META_LOCATIONS = "cold_locations"
META_TEMPS = "kroger_temps"
#: Grocy's product → location map is refreshed at most this often.
REFRESH_S = 600.0
#: A Kroger "not found" / old Kroger Restock is asked again after this long.
UNKNOWN_RETRY_S = 7 * 86400.0
COLD_NAME = re.compile(r"fridge|refrigerat|freez|cooler|chest|ice ?box", re.I)
FREEZER_NAME = re.compile(r"freez|chest", re.I)
KROGER_COLD = {"refrigerated": "fridge", "frozen": "freezer"}

LookupFn = Callable[[str], Awaitable[dict[str, Any] | None]]


class ColdStorage:
    """Which products live in the fridge / freezer, and where to book them."""

    def __init__(
        self,
        store: Store,
        grocy: GrocyClient,
        *,
        pantry_id: int,
        lookup: LookupFn | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        clock: Callable[[], float] = time.time,
    ) -> None:
        """Create; call :meth:`load` before use."""
        self.store = store
        self.grocy = grocy
        self.pantry_id = pantry_id
        self.lookup = lookup
        self.monotonic = monotonic
        self.clock = clock
        self.enabled = False
        #: Chosen cold location ids (None: the automatic choice).
        self.chosen: list[int] | None = None
        self.locations: list[dict[str, Any]] = []
        self.product_location: dict[int, int] = {}
        #: product id → {"t": "fridge"|"freezer"|"ambient"|"", "at": epoch}
        self.temps: dict[int, dict[str, Any]] = {}
        self.error: str | None = None
        self._refreshed = -REFRESH_S

    async def load(self) -> None:
        """Restore the setting and what Kroger said."""
        self.enabled = await self.store.get_meta(META_ENABLED) == "1"
        raw = await self.store.get_meta(META_LOCATIONS)
        try:
            chosen = json.loads(raw) if raw else None
            self.chosen = [int(v) for v in chosen] if isinstance(chosen, list) else None
        except TypeError, ValueError:
            self.chosen = None
        raw = await self.store.get_meta(META_TEMPS)
        try:
            data = json.loads(raw) if raw else {}
            self.temps = {int(k): v for k, v in data.items() if isinstance(v, dict)}
        except TypeError, ValueError, AttributeError:
            self.temps = {}

    # Settings --------------------------------------------------------------------

    async def set_enabled(self, on: bool) -> None:
        """Turn "Don't tag fridge and freezer items" on or off."""
        self.enabled = on
        await self.store.set_meta(META_ENABLED, "1" if on else "0")
        if on:
            await self.refresh(force=True)

    async def set_locations(self, ids: list[int] | None) -> None:
        """Choose the cold locations (None: back to the automatic choice)."""
        self.chosen = None if ids is None else sorted(set(ids) - {self.pantry_id})
        await self.store.set_meta(
            META_LOCATIONS, "" if self.chosen is None else json.dumps(self.chosen)
        )

    def auto_locations(self) -> list[int]:
        """Grocy freezers and locations named like a fridge / freezer."""
        return [
            loc["id"]
            for loc in self.locations
            if loc["id"] != self.pantry_id
            and (loc["is_freezer"] or COLD_NAME.search(loc["name"]))
        ]

    def cold_locations(self) -> list[int]:
        """Return the cold locations in use."""
        return self.chosen if self.chosen is not None else self.auto_locations()

    def _is_freezer(self, loc: dict[str, Any]) -> bool:
        return bool(loc["is_freezer"] or FREEZER_NAME.search(loc["name"]))

    # Grocy --------------------------------------------------------------------------

    async def refresh(self, *, force: bool = False) -> None:
        """Re-read Grocy's locations and product locations (at most every 10 min)."""
        if not force and self.monotonic() - self._refreshed < REFRESH_S:
            return
        self._refreshed = self.monotonic()
        try:
            self.locations = await self.grocy.locations()
            self.product_location = await self.grocy.product_locations()
            self.error = None
        except GrocyError as err:
            self.error = str(err)
            _LOGGER.warning("Couldn't read Grocy locations: %s", err)

    def note_product(self, product_id: int, location_id: int) -> None:
        """Remember a product just created at ``location_id`` (no refresh needed)."""
        self.product_location[product_id] = location_id

    # Kroger ---------------------------------------------------------------------------

    async def learn(self, product_id: int, barcode: str) -> None:
        """Ask Kroger once whether a product is kept cold (only while on)."""
        if not self.enabled or self.lookup is None:
            return
        known = self.temps.get(product_id)
        if known is not None and (
            known.get("t") or self.clock() - float(known.get("at", 0)) < UNKNOWN_RETRY_S
        ):
            return
        info = await self.lookup(barcode)
        raw = str((info or {}).get("temperature") or "").strip().casefold()
        kind = KROGER_COLD.get(raw, "ambient" if raw else "")
        self.temps[product_id] = {"t": kind, "at": self.clock()}
        await self.store.set_meta(META_TEMPS, json.dumps(self.temps))
        if kind in ("fridge", "freezer"):
            _LOGGER.info("Kroger: product %d is kept in the %s", product_id, kind)

    # Decisions ------------------------------------------------------------------------

    def kind(self, product_id: int) -> str | None:
        """Return "fridge" / "freezer" for a cold product, else None (setting ignored)."""
        loc_id = self.product_location.get(product_id)
        cold = set(self.cold_locations())
        if loc_id in cold:
            loc = next((x for x in self.locations if x["id"] == loc_id), None)
            return "freezer" if loc is not None and self._is_freezer(loc) else "fridge"
        t = (self.temps.get(product_id) or {}).get("t")
        return t if t in ("fridge", "freezer") else None

    def skips(self, product_id: int) -> bool:
        """Whether a product skips tags because it's kept cold."""
        return self.enabled and self.kind(product_id) is not None

    def ids(self) -> set[int]:
        """Every product that skips tags because it's kept cold."""
        if not self.enabled:
            return set()
        cold = set(self.cold_locations())
        out = {pid for pid, loc in self.product_location.items() if loc in cold}
        out |= {
            pid for pid, t in self.temps.items() if t.get("t") in ("fridge", "freezer")
        }
        return out

    def location_for(self, product_id: int) -> int:
        """Grocy location for an untagged unit of ``product_id``."""
        if not self.skips(product_id):
            return self.pantry_id
        loc_id = self.product_location.get(product_id)
        cold = self.cold_locations()
        if loc_id in cold:
            return loc_id
        want_freezer = self.kind(product_id) == "freezer"
        for loc in self.locations:
            if loc["id"] in cold and self._is_freezer(loc) == want_freezer:
                return int(loc["id"])
        return int(cold[0]) if cold else self.pantry_id

    def state(self) -> dict[str, Any]:
        """For ``/api/state`` (Settings)."""
        cold = set(self.cold_locations())
        return {
            "enabled": self.enabled,
            "auto": self.chosen is None,
            "error": self.error,
            "products": len(self.ids()) if self.enabled else None,
            "locations": [
                {
                    "id": loc["id"],
                    "name": loc["name"],
                    "cold": loc["id"] in cold,
                    "freezer": self._is_freezer(loc),
                    "pantry": loc["id"] == self.pantry_id,
                }
                for loc in self.locations
            ],
        }
