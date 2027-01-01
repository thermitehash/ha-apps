"""Ingress web page and JSON API.

Only the Supervisor's ingress proxy (172.30.32.2) may connect, unless the
allow list says otherwise (tests, local development). The proxy names the Home
Assistant user in headers a browser can't set. Administrators may do everything; every
other user may only read the latest call, for the dashboard card; a request that
names nobody gets nothing. Every write needs the per-start CSRF token the page
is served with.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import asdict
from datetime import datetime, timedelta
import html
import json
import logging
from pathlib import Path
import secrets
from typing import Any

from aiohttp import web

from .calls import (
    ALARM_TYPES,
    CARDS,
    GROUPS,
    KINDS,
    NO_EMD,
    SEVERITIES,
    age_from_typing,
)
from .current import current_call
from .ha import HomeAssistantError
from .help import NEEDS
from .history import History
from .pages import missing_pages
from .pipeline import EDITABLE, Pipeline
from .rules import LEVELS, parse_rules
from .sorting import typed_fields
from .sources import (
    FtrLinkSource,
    FtrPage,
    SourceError,
    looks_like_history,
    parse_ftr,
    parse_history,
)
from .stats import quick_stats
from .store import KEY, Call
from .tools import read_screenshot

_LOGGER = logging.getLogger(__name__)

INGRESS_PROXY = "172.30.32.2"
USER_HEADER = "X-Remote-User-Id"
GROUPS_HEADER = "X-Remote-User-Groups"
ADMIN_GROUP = "system-admin"
STATIC_DIR = Path(__file__).parent / "static"
ALLOW_KEY: web.AppKey[frozenset[str]] = web.AppKey("allow", frozenset)
MAX_UPLOAD = 15 * 1024 * 1024
# The alert can arrive before the recording is uploaded (about 40 s).
UPLOAD_WAITS = (10.0, 20.0, 30.0)
# A page in the History list is only news for this long.
NEWS = timedelta(minutes=30)


def ftr_source(page: FtrPage) -> FtrLinkSource:
    """Return the source for a shared FireTextResponse page."""
    return FtrLinkSource(page, waits=() if is_old(page) else UPLOAD_WAITS)


def is_old(page: FtrPage) -> bool:
    """Whether a page from the History list is too old to alert for."""
    return page.listed and datetime.now() - page.paged_at > NEWS


def may(request: web.Request) -> bool:
    """Whether the user the ingress proxy names may do this."""
    if "*" in request.app[ALLOW_KEY]:
        return True  # Tests and local development, without the proxy.
    if not request.headers.get(USER_HEADER):
        return False
    if ADMIN_GROUP in request.headers.get(GROUPS_HEADER, "").split(","):
        return True
    return request.method == "GET" and request.path == "/api/current"


class PagesWeb:
    """The aiohttp application."""

    def __init__(
        self,
        pipeline: Pipeline,
        version: str,
        *,
        allow: frozenset[str] = frozenset({INGRESS_PROXY}),
        source: Callable[[FtrPage], FtrLinkSource] = ftr_source,
    ) -> None:
        """Build routes."""
        self.pipeline = pipeline
        self.version = version
        self.token = secrets.token_urlsafe(24)
        self._source = source
        self._correcting = asyncio.Lock()
        self._sorting: set[str] = set()
        self.app = web.Application(
            middlewares=[self._guard], client_max_size=MAX_UPLOAD
        )
        self.app[ALLOW_KEY] = allow
        r = self.app.router
        r.add_get("/", self.index)
        r.add_get("/api/calls", self.api_calls)
        r.add_get("/api/places", self.api_places)
        r.add_static("/static", STATIC_DIR)
        r.add_post("/api/rules", self.api_rules)
        r.add_post("/api/test", self.api_test)
        r.add_post("/api/settings", self.api_settings)
        r.add_get("/api/current", self.api_current)
        r.add_post("/api/submit", self.api_submit)
        r.add_post("/api/screenshot", self.api_screenshot)
        r.add_get("/api/calls/{key}/audio", self.api_audio)
        r.add_post("/api/calls/{key}/retry", self.api_retry)
        r.add_post("/api/calls/{key}/correct", self.api_correct)
        r.add_post("/api/calls/{key}/look_up", self.api_look_up)
        r.add_post("/api/calls/{key}/sort_out", self.api_sort_out)
        r.add_get("/api/calls/{key}/words", self.api_words)
        r.add_post("/api/calls/{key}/words", self.api_fix_word)
        r.add_get("/api/calls/{key}/times", self.api_times)
        r.add_post("/api/misheard/remove", self.api_forget)
        r.add_post("/api/calls/{key}/delete", self.api_delete)
        self._runner: web.AppRunner | None = None

    async def start(self, host: str, port: int) -> None:
        """Serve on ``host:port``."""
        self._runner = web.AppRunner(self.app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, host, port).start()
        _LOGGER.info("Fire Pages page listening on %s:%d (ingress)", host, port)

    async def stop(self) -> None:
        """Stop serving."""
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    def submit_text(self, text: str) -> Call:
        """Start the page named in a link, a notification or a screenshot."""
        return self._submit(parse_ftr(text, self.pipeline.settings.department))

    def _submit(self, page: FtrPage) -> Call:
        return self.pipeline.submit(
            page.stamp,
            page.paged_at,
            self._source(page),
            page.number,
            quiet=is_old(page),
        )

    def submit_history(self, texts: list[str]) -> dict[str, object]:
        """Start every page in a History list that isn't in the app yet."""
        pages, unread = parse_history(
            texts, self.pipeline.settings.department, datetime.now().date()
        )
        if not pages:
            raise SourceError(
                "No page could be read from that list. Each page needs its "
                "PAGE CALL row and the date above it in the picture."
            )
        have = {c.key for c in self.pipeline.store.all() if c.status != "failed"}
        for page in pages:
            self._submit(page)
        known = sum(page.stamp in have for page in pages)
        return {"added": len(pages) - known, "known": known, "unread": unread}

    @web.middleware
    async def _guard(
        self,
        request: web.Request,
        handler: Callable[[web.Request], Awaitable[web.StreamResponse]],
    ) -> web.StreamResponse:
        allow = request.app[ALLOW_KEY]
        if "*" not in allow and request.remote not in allow:
            _LOGGER.warning("Refused request from %s (not ingress)", request.remote)
            raise web.HTTPForbidden(text="Open Fire Pages from Home Assistant")
        if not may(request):
            raise web.HTTPForbidden(
                text="Only Home Assistant administrators can open Fire Pages."
            )
        if request.method == "POST" and request.headers.get("X-CSRF") != self.token:
            raise web.HTTPForbidden(text="Reload the page and try again")
        key = request.match_info.get("key")
        if key is not None and not KEY.match(key):
            raise web.HTTPNotFound
        try:
            return await handler(request)
        except SourceError as err:
            return web.json_response({"error": str(err)}, status=400)
        except HomeAssistantError as err:
            return web.json_response(
                {"error": f"Home Assistant said: {err}"}, status=502
            )

    async def index(self, request: web.Request) -> web.Response:
        """Serve the page with the ingress prefix and CSRF token baked in."""
        base = request.headers.get("X-Ingress-Path", "").rstrip("/")
        boot = {
            "base": base,
            "csrf": self.token,
            "groups": GROUPS,
            "severities": SEVERITIES,
            "no_emd": NO_EMD,
            "alarm_types": ALARM_TYPES,
            "needs": NEEDS,
            "sorts": self.pipeline.sorts,
            "cards": [[number, name] for number, name in CARDS.items()],
            "kinds": {k: {"label": v[0], "group": v[1]} for k, v in KINDS.items()},
        }
        page = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
        page = page.replace(
            "__BOOT__", html.escape(json.dumps(boot), quote=True)
        ).replace("__VERSION__", html.escape(self.version))
        page = page.replace("__BASE__", html.escape(base, quote=True))
        return web.Response(
            text=page,
            content_type="text/html",
            headers={"Cache-Control": "no-store"},
        )

    def _view(self, call: Call, history: History | None = None) -> dict[str, object]:
        history = history or self.pipeline.history()
        # The page asks for the words of one call when it needs them.
        saved = {k: v for k, v in asdict(call).items() if k != "words"}
        saved["corrected"].pop("words", None)
        return saved | {
            "room_label": call.room_label,
            "same_patient": [c.key for c in history.same_patient(call)],
            "title": call.title,
            "audio": self.pipeline.store.audio(call.key) is not None,
            "needs": self.pipeline.needs(call),
        }

    async def api_calls(self, request: web.Request) -> web.Response:
        """Every kept call, and which settings are missing."""
        settings = self.pipeline.settings
        missing = [
            name
            for name, value in (
                ("department", settings.department),
                ("speech_entity", settings.speech_entity),
                ("ai_entity", settings.ai_entity),
            )
            if not value
        ]
        calls = self.pipeline.store.all()
        history = self.pipeline.history(calls)
        return web.json_response(
            {
                "calls": [self._view(c, history) for c in calls],
                "stats": quick_stats(calls, datetime.now().astimezone()),
                "gaps": missing_pages(calls),
                "missing": missing,
                "departments": self.pipeline.departments(),
                "rules": self.pipeline.rules.as_json(),
                "home": await self.pipeline.read_home(),
                "phones": len(settings.notify),
                "recordings": self._recordings(),
                "settings": asdict(self.pipeline.prefs.now),
                "misheard": self.pipeline.misheard.view(),
            },
            headers={"Cache-Control": "no-store"},
        )

    async def api_places(self, request: web.Request) -> web.Response:
        """Known businesses and addresses, to suggest while typing."""
        return web.json_response(
            [
                {"name": p.name, "address": p.address, "calls": p.calls}
                for p in self.pipeline.book().places
            ],
            headers={"Cache-Control": "no-store"},
        )

    async def api_submit(self, request: web.Request) -> web.Response:
        """Start a page from pasted text."""
        text = (await _body(request)).get("text")
        if not isinstance(text, str) or len(text) > 20000:
            raise SourceError("Bad request")
        return web.json_response(self._view(self.submit_text(text)))

    async def api_screenshot(self, request: web.Request) -> web.Response:
        """Start the page, or the list of pages, in a screenshot.

        The picture is read on this machine and not kept.
        """
        problem = SourceError("No page recording link found in that picture.")
        lists = []
        async for text in read_screenshot(await request.read()):
            if looks_like_history(text):
                lists.append(text)
                continue
            try:
                return web.json_response(self._view(self.submit_text(text)))
            except SourceError as err:
                problem = err
        if lists:
            return web.json_response(self.submit_history(lists))
        raise problem

    async def api_audio(self, request: web.Request) -> web.StreamResponse:
        """Play the recording."""
        path = self.pipeline.store.audio(request.match_info["key"])
        if path is None:
            raise web.HTTPNotFound
        return web.FileResponse(
            path, headers={"Content-Type": "audio/mpeg", "Cache-Control": "no-store"}
        )

    async def api_retry(self, request: web.Request) -> web.Response:
        """Run a failed page again."""
        key = request.match_info["key"]
        if self.pipeline.store.get(key) is None:
            raise web.HTTPNotFound
        return web.json_response(self._view(self.submit_text(f"PAGE AUDIO {key}")))

    async def api_correct(self, request: web.Request) -> web.Response:
        """Save corrected fields and work out the map and risk again."""
        key = request.match_info["key"]
        if self.pipeline.running(key):
            raise SourceError("Still working on that one. Try again in a moment.")
        changes = _changes(await _body(request))
        # One at a time: two at once would each save without the other's changes.
        async with self._correcting:
            call = self.pipeline.store.get(key)
            if call is None:
                raise web.HTTPNotFound
            self._check_repeat(call, changes.get("repeat_of", ""))
            await self.pipeline.correct(call, changes)
        return web.json_response(self._view(call))

    async def api_look_up(self, request: web.Request) -> web.Response:
        """Say where an address is on the map, before it is saved."""
        call = self.pipeline.store.get(request.match_info["key"])
        if call is None:
            raise web.HTTPNotFound
        address = (await _body(request)).get("address")
        if not isinstance(address, str) or len(address) > 2000:
            raise SourceError("Bad request")
        return web.json_response(
            await self.pipeline.look_up(call, address.strip()),
            headers={"Cache-Control": "no-store"},
        )

    async def api_sort_out(self, request: web.Request) -> web.Response:
        """Ask the AI what was said. The page shows it; nothing is saved."""
        key = request.match_info["key"]
        if self.pipeline.running(key) or key in self._sorting:
            raise SourceError("Still working on that one. Try again in a moment.")
        call = self.pipeline.store.get(key)
        if call is None:
            raise web.HTTPNotFound
        try:
            typed = typed_fields((await _body(request)).get("typed"))
        except ValueError as err:
            raise SourceError(str(err)) from None
        self._sorting.add(key)
        try:
            found = await self.pipeline.sort_out(call, typed)
        finally:
            self._sorting.discard(key)
        return web.json_response(found, headers={"Cache-Control": "no-store"})

    def _words(self, call: Call) -> web.Response:
        return web.json_response(
            {
                "words": self.pipeline.words(call),
                "transcript": call.transcript,
                "edited": "transcript" in call.corrected,
                # A fix can change the address, and with it the place.
                "address": call.address,
                "address_sure": call.address_sure,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def api_words(self, request: web.Request) -> web.Response:
        """One call's transcript, word by word."""
        call = self.pipeline.store.get(request.match_info["key"])
        if call is None:
            raise web.HTTPNotFound
        return self._words(call)

    async def api_times(self, request: web.Request) -> web.Response:
        """About when each word of the transcript was said."""
        call = self.pipeline.store.get(request.match_info["key"])
        if call is None:
            raise web.HTTPNotFound
        return web.json_response(
            await self.pipeline.times(call), headers={"Cache-Control": "no-store"}
        )

    async def api_fix_word(self, request: web.Request) -> web.Response:
        """Save one fixed or confirmed phrase, or undo them all."""
        key = request.match_info["key"]
        if self.pipeline.running(key):
            raise SourceError("Still working on that one. Try again in a moment.")
        body = await _body(request)
        async with self._correcting:
            call = self.pipeline.store.get(key)
            if call is None:
                raise web.HTTPNotFound
            if body.get("reset") is True:
                self.pipeline.reset_words(call)
                return self._words(call)
            start, end = body.get("start"), body.get("end")
            was, text = body.get("was"), body.get("text")
            if (
                type(start) is not int
                or type(end) is not int
                or not isinstance(was, str)
                or not isinstance(text, str)
                or len(text) > 500
            ):
                raise SourceError("Bad request")
            await self.pipeline.fix_word(call, start, end, was, text)
        return self._words(call)

    async def api_forget(self, request: web.Request) -> web.Response:
        """Take one entry off the list of misheard words."""
        body = await _body(request)
        self.pipeline.misheard.remove(str(body.get("heard")), str(body.get("meant")))
        return web.json_response({"misheard": self.pipeline.misheard.view()})

    def _check_repeat(self, call: Call, main: str) -> None:
        """Repeats join one main call; a chain would hide pages."""
        if not main:
            return
        calls = {c.key: c for c in self.pipeline.store.all()}
        if main == call.key or main not in calls or calls[main].repeat_of:
            raise SourceError("Choose another call for this page.")
        if any(c.repeat_of == call.key for c in calls.values()):
            raise SourceError("Other pages are joined to this one. Move those first.")

    def _recordings(self) -> dict[str, int]:
        count, size = self.pipeline.store.audio_use()
        calls = self.pipeline.store.all()
        waiting = sum(
            self.pipeline.store.audio(c.key) is not None
            and bool(self.pipeline.needs(c))
            for c in calls
        )
        return {"count": count, "bytes": size, "waiting": waiting}

    async def api_settings(self, request: web.Request) -> web.Response:
        """Save the settings chosen on the page."""
        prefs = self.pipeline.prefs
        try:
            prefs.save(prefs.now.changed(await _body(request)))
        except ValueError as err:
            raise SourceError(str(err)) from None
        self.pipeline.store.on_change()
        return web.json_response(asdict(prefs.now))

    async def api_current(self, request: web.Request) -> web.Response:
        """Return the latest call, for the dashboard card."""
        now = datetime.now().astimezone()
        patient = request.query.get("patient") == "1"
        calls = self.pipeline.store.all()
        current = current_call(calls)
        minutes = self.pipeline.prefs.now.recent_minutes
        # The page may still turn out to repeat the call that is showing.
        reading = any(
            call.status == "working"
            and not call.quiet
            and self.pipeline.running(call.key)
            for call in calls
        )
        return web.json_response(
            {
                "now": now.isoformat(),
                "reading": reading,
                "recent": current is not None and current.recent(minutes, now),
                "call": current
                and current.view(self.pipeline.history(calls), patient=patient),
            },
            headers={"Cache-Control": "no-store"},
        )

    async def api_rules(self, request: web.Request) -> web.Response:
        """Replace the notification rules."""
        try:
            rules = parse_rules((await _body(request)).get("rules"))
        except ValueError as err:
            raise SourceError(str(err)) from err
        self.pipeline.rules.save(rules)
        return web.json_response({"rules": self.pipeline.rules.as_json()})

    async def api_test(self, request: web.Request) -> web.Response:
        """Send a test notification."""
        level = (await _body(request)).get("level")
        if level not in LEVELS or level == "none":
            raise SourceError("Choose how it alerts.")
        sent = await self.pipeline.test_alert(level)
        if not sent:
            raise SourceError("No phone was reached. Check the phones to notify.")
        return web.json_response({"sent": len(sent)})

    async def api_delete(self, request: web.Request) -> web.Response:
        """Delete a call and its recording."""
        key = request.match_info["key"]
        if self.pipeline.running(key):
            raise SourceError("Still working on that one. Try again in a moment.")
        self.pipeline.delete(key)
        return web.json_response({"ok": True})


async def _body(request: web.Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise SourceError("Bad request")
    return body


def _changes(body: dict[str, Any]) -> dict[str, Any]:
    """Check corrections from the page."""
    changes: dict[str, Any] = {}
    for name in EDITABLE:
        if name not in body:
            continue
        value = body[name]
        if not isinstance(value, str) or len(value) > (
            10000 if name == "transcript" else 2000
        ):
            raise SourceError("Bad request")
        changes[name] = value.strip()
    if "kind" in changes and changes["kind"] not in KINDS:
        raise SourceError("Choose a kind of call.")
    changes |= _answers(body)
    if "paged_at" in changes:
        try:
            when = datetime.fromisoformat(changes["paged_at"])
        except ValueError as err:
            raise SourceError("That isn't a real date and time.") from err
        changes["paged_at"] = when.replace(tzinfo=None).isoformat()
    if "page_number" in body:
        number = str(body["page_number"]).strip() or "0"
        if not (number.isascii() and number.isdigit() and len(number) <= 3):
            raise SourceError("The page number must be from 1 to 999.")
        changes["page_number"] = int(number)
    if "repeat_of" in body:
        if not isinstance(body["repeat_of"], str):
            raise SourceError("Bad request")
        changes["repeat_of"] = body["repeat_of"]
    if "point" in body:
        changes["point"] = _point(body["point"])
    return changes


def _answers(body: dict[str, Any]) -> dict[str, Any]:
    """Check the age, the severity or type, and the answers to the app's questions."""
    changes: dict[str, Any] = {}
    if "age" in body:
        age = age_from_typing(str(body["age"]).strip())
        if age is None:
            raise SourceError("Type the age as a number, or such as 6 months.")
        changes["age"] = age
    if "mutual_aid" in body:
        changes |= _mutual_aid(body)
    if "severity" in body:
        if body["severity"] not in ("", NO_EMD, *SEVERITIES):
            raise SourceError("Choose a severity.")
        changes["severity"] = body["severity"]
    if "alarm_type" in body:
        if body["alarm_type"] not in ("", *ALARM_TYPES):
            raise SourceError("Choose a type.")
        changes["alarm_type"] = body["alarm_type"]
    for name in ("address_right", "reviewed"):
        if body.get(name) is True:
            changes[name] = True
    if "checked" in body:
        asked = body["checked"]
        if not isinstance(asked, list) or not all(
            isinstance(name, str) and name in NEEDS for name in asked
        ):
            raise SourceError("Bad request")
        changes["checked"] = asked
    return changes


def _mutual_aid(body: dict[str, Any]) -> dict[str, Any]:
    """Check the box and the department; without the box there is none."""
    name = body.get("aid_to", "")
    if not isinstance(body["mutual_aid"], bool) or not isinstance(name, str):
        raise SourceError("Bad request")
    name = " ".join(name.split())
    if len(name) > 100:
        raise SourceError("That department name is too long.")
    return {
        "mutual_aid": body["mutual_aid"],
        "aid_to": name if body["mutual_aid"] else "",
    }


def _point(value: Any) -> list[float] | None:
    if value is None:
        return None
    try:
        latitude, longitude = (float(v) for v in value)
    except (TypeError, ValueError) as err:
        raise SourceError("Bad request") from err
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise SourceError("Bad request")
    return [round(latitude, 6), round(longitude, 6)]
