"""Who may see what: the ingress proxy names the user in its headers."""

from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer
import pytest

from fire_pages.web import PagesWeb

from .conftest import Rig

USER = {"X-Remote-User-Id": "someone", "X-Remote-User-Groups": "system-users"}
ADMIN = {"X-Remote-User-Id": "boss", "X-Remote-User-Groups": "system-admin,other"}


@pytest.mark.parametrize(
    ("headers", "card", "rest"),
    [
        (ADMIN, 200, 200),
        (USER, 200, 403),
        ({"X-Remote-User-Id": "someone"}, 200, 403),
        # Nobody named, so nothing is shown.
        ({}, 403, 403),
        ({"X-Remote-User-Groups": "system-admin"}, 403, 403),
        (USER | {"X-Remote-User-Groups": "not-system-admin"}, 200, 403),
    ],
)
async def test_everyone_sees_the_card_and_administrators_the_app(
    rig: Rig, headers: dict[str, str], card: int, rest: int
) -> None:
    page = PagesWeb(rig.pipeline, "9.9.9", allow=frozenset({"127.0.0.1"}))
    async with TestClient(TestServer(page.app), headers=headers) as client:
        assert (await client.get("/api/current?patient=1")).status == card
        for path in ("/", "/api/calls", "/api/places", "/static/app.js"):
            assert (await client.get(path)).status == rest, path
        audio = (await client.get("/api/calls/01022026153045/audio")).status
        assert audio == (404 if rest == 200 else 403)
        saved = await client.post(
            "/api/settings", json={"audio_days": 9}, headers={"X-CSRF": page.token}
        )
        assert saved.status == rest
        assert (await client.post("/api/current")).status in (403, 405)
