from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from phone_pairing.ha import HomeAssistant
from phone_pairing.web import PairingWeb

from .fake_ha import TOKEN, FakeHA


@dataclass
class Rig:
    fake: FakeHA
    page: PairingWeb
    client: TestClient[web.Request, web.Application]


@pytest.fixture
async def rig() -> AsyncIterator[Rig]:
    fake = FakeHA()
    server = TestServer(fake.app)
    await server.start_server()
    url = str(server.make_url("/api/websocket")).replace("http://", "ws://")
    page = PairingWeb(HomeAssistant(url, TOKEN), "9.9.9", allow=frozenset({"*"}))
    client = TestClient(TestServer(page.app))
    await client.start_server()
    try:
        yield Rig(fake, page, client)
    finally:
        await client.close()
        await server.close()
