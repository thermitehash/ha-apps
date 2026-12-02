"""Best-by dates for unloaded groceries (0.4.8).

While unloading, the web UI offers an optional **Best by** date for the item
just scanned (1 week, 2 weeks, 1 month, 3 months, 1 year or a date). Setting
it

1. changes the best-before date of that product's units already in Grocy that
   were bought in the last 2 days (Kroger deliveries booked straight away,
   No-tags purchases at the scan), and
2. is remembered for 24 hours, so units booked later (Not tagging, a tag
   linked on the station, a stock-take purchase) get the same date.

Without a chosen date, a unit gets the product's default best-before days
from Grocy. A product with no default (0 days) is booked as "never expires"
(Grocy's 2999-12-31) instead of Grocy's own fallback, which is *today* and
made every new product show as expired the next morning.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
import logging
import time

from .grocy import GrocyClient, GrocyError

_LOGGER = logging.getLogger(__name__)

#: Grocy's "never expires" date.
NEVER = "2999-12-31"
#: A chosen date is used for units booked this long after it was set.
REMEMBER_S = 24 * 3600.0
#: Units bought this many days back are changed when a date is chosen.
RECENT_DAYS = 2


def default_best_before(days: int | None, now: float) -> str:
    """Best-before date from Grocy's default days (0/None/-1: never expires)."""
    if days is None or days <= 0:
        return NEVER
    return (datetime.fromtimestamp(now, UTC) + timedelta(days=days)).date().isoformat()


def parse_date(raw: str) -> str:
    """Validate a ``YYYY-MM-DD`` date; raise ValueError otherwise."""
    return date.fromisoformat(raw.strip()).isoformat()


class BestBy:
    """Best-by dates chosen while unloading."""

    def __init__(
        self, grocy: GrocyClient, *, clock: Callable[[], float] = time.time
    ) -> None:
        """Create with nothing chosen."""
        self.grocy = grocy
        self.clock = clock
        #: product id → (date, when it was chosen)
        self.chosen: dict[int, tuple[str, float]] = {}

    def remembered(self, product_id: int) -> str | None:
        """Return the date chosen for ``product_id`` in the last 24 hours, if any."""
        hit = self.chosen.get(product_id)
        if hit is None:
            return None
        if self.clock() - hit[1] > REMEMBER_S:
            del self.chosen[product_id]
            return None
        return hit[0]

    async def date_for(self, product_id: int) -> str | None:
        """Best-before date for a unit booked now (None: let Grocy decide)."""
        chosen = self.remembered(product_id)
        if chosen is not None:
            return chosen
        try:
            product = await self.grocy.product(product_id)
        except GrocyError as err:
            _LOGGER.debug("No default best-before for %d: %s", product_id, err)
            return None
        return default_best_before(product.default_best_before_days, self.clock())

    async def choose(self, product_id: int, best_by: str | None) -> int:
        """Set (or clear) the date; return how many units in Grocy changed."""
        if best_by is None:
            self.chosen.pop(product_id, None)
            return 0
        best_by = parse_date(best_by)
        now = self.clock()
        self.chosen[product_id] = (best_by, now)
        since = (
            (datetime.fromtimestamp(now, UTC) - timedelta(days=RECENT_DAYS))
            .date()
            .isoformat()
        )
        changed = 0.0
        for entry in await self.grocy.entries(product_id):
            if entry.entry_id is None or entry.best_before == best_by:
                continue
            if entry.purchased is not None and entry.purchased < since:
                continue
            await self.grocy.set_best_before(entry, best_by)
            changed += entry.amount
        return round(changed)

    def state(self) -> dict[str, str]:
        """For ``/api/state``: product id → chosen date (last 24 hours)."""
        return {
            str(pid): d
            for pid in list(self.chosen)
            if (d := self.remembered(pid)) is not None
        }
