from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
import io
import math
from pathlib import Path
import struct
from typing import Any
import wave

from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from fire_pages.ha import HomeAssistant
from fire_pages.overture import Addresses
from fire_pages.pipeline import Pipeline, Settings
from fire_pages.places import Places
from fire_pages.roads import Roads
from fire_pages.rules import RuleBook
from fire_pages.sources import FtrLinkSource, FtrPage
from fire_pages.store import Store
from fire_pages.web import PagesWeb

TOKEN = "test-token"
STAMP = "01022026153045"
FOLDER = "ftr000a"
LINK = f"http://ftrpage.com/{FOLDER}/FTR000%20PAGE%20AUDIO%20{STAMP}.mp3"
HOME = (40.0, -89.0)
DETAILS = {
    "nature": "Smoke alarm",
    "address": "123 Example Street",
    "cross_streets": "First and Second",
    "units": "Engine 1, Tanker 2",
    "details": "Alarm company reports a kitchen detector.",
    "unsure": "House number may be 123 or 133.",
}


def tone() -> bytes:
    """Half a second of a made-up tone, standing in for a recording."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setparams((1, 2, 8000, 0, "NONE", ""))
        wav.writeframes(
            b"".join(
                struct.pack("<h", int(8000 * math.sin(i / 3))) for i in range(4000)
            )
        )
    return out.getvalue()


@dataclass
class FakeHA:
    """Core's websocket, REST, speech-to-text and an AI task; and FTR's server."""

    transcript: str = "Engine 1 respond to 123 Example Street"
    details: Any = field(
        default_factory=lambda: DETAILS | {"kind": "fire_alarm", "address_sure": True}
    )
    points: list[tuple[float, float]] = field(default_factory=lambda: [(40.1, -89.0)])
    matched: str = ""
    roads: list[str] = field(default_factory=lambda: ["Example Street", "Test Road"])
    road_queries: list[str] = field(default_factory=list)
    businesses: list[dict[str, Any]] = field(default_factory=list)
    # A folder of release files, as the open map's file server has them.
    overture: Path | None = None
    overture_reads: list[str] = field(default_factory=list)
    lookups: list[str] = field(default_factory=list)
    ai_status: int = 200
    missing: int = 0
    audio_type: str = "audio/mpeg"
    wav: bytes = b""
    ai_body: dict[str, Any] = field(default_factory=dict)
    # Home Assistant's media folder, and what the AI was lent from it.
    media: Path = Path("/nowhere")
    lent: bytes = b""
    downloads: list[str] = field(default_factory=list)
    pushes: list[tuple[str, Any]] = field(default_factory=list)
    fired: list[tuple[str, Any]] = field(default_factory=list)
    sockets: dict[str, web.WebSocketResponse] = field(default_factory=dict)
    resources: list[dict[str, Any]] | None = field(default_factory=list)

    def app(self) -> web.Application:
        app = web.Application()
        app.router.add_get("/core/websocket", self.ws)
        app.router.add_post("/core/api/stt/{entity}", self.stt)
        app.router.add_post("/core/api/services/ai_task/generate_data", self.ai)
        app.router.add_post("/core/api/services/notify/{name}", self.notify)
        app.router.add_post("/core/api/events/{name}", self.event)
        app.router.add_get("/core/api/config", self.config)
        app.router.add_post("/overpass", self.overpass)
        app.router.add_get("/census", self.census)
        app.router.add_get("/overture/{key:.*}", self.map_file)
        app.router.add_get("/ftr/{name}", self.recording)
        return app

    async def ws(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        assert (await ws.receive_json())["access_token"] == TOKEN
        await ws.send_json({"type": "auth_ok"})
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                break
            body = msg.json()
            if body["type"].startswith("lovelace/"):
                await ws.send_json(self.lovelace(body))
                continue
            self.sockets[body["event_type"]] = ws
            await ws.send_json({"id": body["id"], "type": "result", "success": True})
        return ws

    def lovelace(self, body: dict[str, Any]) -> dict[str, Any]:
        """Dashboard resources; None means they are kept in YAML."""
        answer = {"id": body["id"], "type": "result", "success": True, "result": None}
        found = self.resources
        if found is None:
            return answer | {"success": False, "error": {"message": "YAML"}}
        match body["type"].rpartition("/")[2]:
            case "resources":
                answer["result"] = found
            case "create":
                found.append({"id": "new", "url": body["url"], "type": "module"})
            case "update":
                [one] = [r for r in found if r["id"] == body["resource_id"]]
                one["url"] = body["url"]
            case "delete":
                self.resources = [r for r in found if r["id"] != body["resource_id"]]
        return answer

    async def stt(self, request: web.Request) -> web.Response:
        assert "sample_rate=16000" in request.headers["X-Speech-Content"]
        self.wav = await request.read()
        return web.json_response({"text": self.transcript, "result": "success"})

    async def ai(self, request: web.Request) -> web.Response:
        assert "return_response" in request.query
        self.ai_body = await request.json()
        self.lent = b""
        for item in self.ai_body.get("attachments", ()):
            name = item["media_content_id"].removeprefix(
                "media-source://media_source/local/"
            )
            self.lent = (self.media / name).read_bytes()
        return web.json_response(
            {"service_response": {"data": self.details}}, status=self.ai_status
        )

    async def notify(self, request: web.Request) -> web.Response:
        self.pushes.append((request.match_info["name"], await request.json()))
        return web.json_response([])

    async def event(self, request: web.Request) -> web.Response:
        self.fired.append((request.match_info["name"], await request.json()))
        return web.json_response({})

    async def config(self, request: web.Request) -> web.Response:
        return web.json_response({"latitude": HOME[0], "longitude": HOME[1]})

    async def overpass(self, request: web.Request) -> web.Response:
        self.road_queries.append(str((await request.post())["data"]))
        elements = [{"tags": {"name": name}} for name in self.roads]
        return web.json_response({"elements": elements + self.businesses})

    async def map_file(self, request: web.Request) -> web.StreamResponse:
        key = request.match_info["key"]
        if self.overture is None:
            raise web.HTTPServiceUnavailable
        if key:
            if request.method == "GET":
                self.overture_reads.append(request.headers["Range"])
            return web.FileResponse(self.overture / key)
        folder = self.overture / request.query["prefix"]
        if "delimiter" in request.query:
            tags = [f"<Prefix>release/{p.name}/</Prefix>" for p in folder.iterdir()]
            return web.Response(text=f"<Prefix>release/</Prefix>{''.join(tags)}")
        files = [p.relative_to(self.overture) for p in folder.rglob("*.parquet")]
        return web.Response(text="".join(f"<Key>{name}</Key>" for name in files))

    async def census(self, request: web.Request) -> web.Response:
        self.lookups.append(request.query["address"])
        matches = [
            {"coordinates": {"x": x, "y": y}, "matchedAddress": self.matched}
            for y, x in self.points
        ]
        return web.json_response({"result": {"addressMatches": matches}})

    async def recording(self, request: web.Request) -> web.Response:
        self.downloads.append(request.match_info["name"])
        if self.missing:
            self.missing -= 1
            raise web.HTTPNotFound
        return web.Response(body=tone(), content_type=self.audio_type)


@dataclass
class Rig:
    fake: FakeHA
    ha: HomeAssistant
    pipeline: Pipeline
    page: PagesWeb
    client: TestClient[web.Request, web.Application]

    async def post(self, path: str, **kwargs: Any) -> tuple[int, Any]:
        resp = await self.client.post(
            path, headers={"X-CSRF": self.page.token}, **kwargs
        )
        return resp.status, await resp.json()

    async def settle(self) -> dict[str, Any]:
        """Wait for the running page, then return the newest call."""
        async with asyncio.timeout(20):
            while self.pipeline._tasks:
                await asyncio.sleep(0.02)
        body = await (await self.client.get("/api/calls")).json()
        call = body["calls"][0]
        assert isinstance(call, dict)
        return call


SETTINGS = Settings(
    department=FOLDER,
    area="Springfield, IL",
    speech_entity="stt.test",
    ai_entity="ai_task.test",
    notify=("notify.phone",),
)


@pytest.fixture
def settings() -> Settings:
    return SETTINGS


@pytest.fixture
async def rig(tmp_path: Path, settings: Settings) -> AsyncIterator[Rig]:
    fake = FakeHA(media=tmp_path / "media")
    fake.media.mkdir()
    server = TestServer(fake.app())
    await server.start_server()
    ha = HomeAssistant(
        str(server.make_url("/core/websocket")).replace("http", "ws", 1), TOKEN
    )

    def source(page: FtrPage) -> FtrLinkSource:
        url = str(server.make_url(f"/ftr/{page.stamp}"))
        return FtrLinkSource(page, url=url, waits=(0.01, 0.01))

    pipeline = Pipeline(
        ha,
        Store(tmp_path / "calls"),
        settings,
        RuleBook(tmp_path / "rules.json"),
        places=Places(str(server.make_url("/census"))),
        roads=Roads(tmp_path / "roads.json", str(server.make_url("/overpass"))),
        addresses=Addresses(
            tmp_path / "addresses.db", str(server.make_url("/overture"))
        ),
        media=fake.media,
    )
    page = PagesWeb(pipeline, "9.9.9", allow=frozenset({"*"}), source=source)
    client = TestClient(TestServer(page.app))
    await client.start_server()
    try:
        yield Rig(fake, ha, pipeline, page, client)
    finally:
        await pipeline.stop()
        await client.close()
        await server.close()
