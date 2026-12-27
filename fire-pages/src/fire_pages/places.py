"""Street address -> coordinates, through the US Census Bureau's geocoder.

Free, no account or key. Only the address is sent: no time, nature or names.
"""

from __future__ import annotations

from typing import Any

import aiohttp

URL = "https://geocoding.geo.census.gov/geocoder/locations/onelineaddress"


class PlaceError(Exception):
    """The lookup service couldn't be reached."""


class Places:
    """Looks up addresses."""

    def __init__(self, url: str = URL) -> None:
        """``url`` is replaced in tests."""
        self._url = url

    async def find(self, address: str) -> tuple[float, float] | None:
        """Return the one place this address can be, or None."""
        # Two candidates is a guess, and a guess must not decide home risk.
        points = {point for _, point in await self.search(address)}
        return points.pop() if len(points) == 1 else None

    async def search(self, address: str) -> list[tuple[str, tuple[float, float]]]:
        """Return every address that may be meant, and where it is."""
        params = {
            "address": address,
            "benchmark": "Public_AR_Current",
            "format": "json",
        }
        timeout = aiohttp.ClientTimeout(total=20)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get(self._url, params=params) as resp,
            ):
                if resp.status != 200:
                    raise PlaceError(f"HTTP {resp.status}")
                body: Any = await resp.json(content_type=None)
            matches = body["result"]["addressMatches"]
            return [
                (
                    str(m.get("matchedAddress", "")),
                    (round(m["coordinates"]["y"], 6), round(m["coordinates"]["x"], 6)),
                )
                for m in matches
            ]
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise PlaceError(type(err).__name__) from err
        except (KeyError, TypeError) as err:
            raise PlaceError("unexpected answer") from err
