"""The Pantry Hub service: reader windows → presence → Grocy journal + MQTT.

``reading_mode: door`` (default): the hub drives the UR4 in command mode over
TCP, from the Home Assistant door entity (see :mod:`pantry_hub.reading`).
``reading_mode: continuous``: the reader's auto mode pushes UDP (fallback).
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable, Coroutine
import contextlib
from dataclasses import dataclass, field
from datetime import date
import json
import logging
import secrets
import time
from typing import Any

from aiochainway import (
    ChainwayError,
    TagRead,
    UR4Client,
    UR4UdpListener,
)

from . import buttons
from .best_by import BestBy
from .cold import ColdStorage
from .config import DOOR_ENTITY_RE, MqttSettings, Options
from .dead_ports import DeadPortMonitor, message as dead_port_message
from .discovery import (
    DISCOVERY_TOPIC,
    EVENTS_TOPIC,
    HA_STATUS_TOPIC,
    LAST_LINK_TOPIC,
    LINKING_SUB,
    PICTURES_COMMAND_TOPIC,
    RESYNC_COMMAND_TOPIC,
    RESYNC_RESULT_TOPIC,
    STATE_TOPIC,
    SWEEP_COMMAND_TOPIC,
    UNLOAD_COMMAND_TOPIC,
    discovery_payload,
    linking_mode_topic,
    linking_result_topic,
    linking_start_topic,
)
from .grocy import GrocyClient, GrocyError, Product, StockBackend
from .ha_api import (
    HomeAssistantApi,
    HomeAssistantApiError,
    HomeAssistantEvents,
    rest_url_from_ws,
)
from .homeassistant import (
    DEAD_PORT_NOTIFICATION_ID,
    READER_CONFIG_NOTIFICATION_ID,
    SUPERVISOR_WS,
    DoorCandidate,
    HomeAssistantDoor,
    door_candidates,
    fetch_states,
)
from .just_bought import EVENT_TYPE, ORDER_UPDATE_EVENT, UNTRACKED_EVENT, JustBought
from .linking import STATION_ID_RE, LinkingManager, LinkResult, best_before_for
from .mqtt import MqttLink
from .pictures import RETRY_DELAYS_S, PictureService
from .presence import Door, PresenceConfig, PresenceEvent, PresenceMachine
from .reader import (
    ClientFactory,
    DiscoverFn,
    ReaderSession,
    WindowResult,
    reader_unique_id,
)
from .reader_config import ReaderConfig
from .reading import Activity, Plan, ReadingConfig, ReadingPlanner
from .scanning import ScanManager, clean_barcode
from .store import Link, Received, Store, iso
from .untagged import GrocyUntagged
from .worker import GrocyWorker

_LOGGER = logging.getLogger(__name__)

TICK_S = 1.0
#: How many arrivals/departures the web UI shows.
RECENT_EVENTS = 20
STATE_EVERY_S = 60.0
TOUCH_EVERY_S = 30.0
PROBE_EVERY_S = 60.0
#: Door mode: connect + ping + disconnect this often while idle.
PROBE_IDLE_S = 600.0
#: Just bought housekeeping (expire old rows) this often.
HOUSEKEEPING_S = 3600.0
#: A manual − / + / Used up can be undone this long (the page shows 5 s).
UNDO_S = 10.0
#: Shutdown never takes (much) longer than this.
STOP_TIMEOUT_S = 10.0
#: A background loop that didn't end is cancelled again after this long.
CANCEL_RETRY_S = 0.5
#: Station "Tag them" goes to before any station has been used.
DEFAULT_STATION = "kroger_scanner"

_COUNTERS = ("last_datagram", "datagrams", "tags", "bad_frames", "dropped_sources")


def _significant(state: dict[str, Any]) -> dict[str, Any]:
    """State without the fast-moving reader traffic counters."""
    reader = {k: v for k, v in state["reader"].items() if k not in _COUNTERS}
    return {**state, "reader": reader}


@dataclass(slots=True)
class ReaderHealth:
    """What the hub knows about the UR4."""

    last_traffic: float | None = None  # monotonic
    last_traffic_wall: float | None = None
    last_probe_ok: float | None = None  # monotonic
    probe_version: str | None = None
    probe_error: str | None = None
    seen_frames: int = 0


@dataclass(slots=True)
class ResyncReport:
    """Last reconcile result."""

    checked_at: float
    checked: int
    differences: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    #: Ambiguous consumes waiting for a person (Grocy may be one unit high).
    review_ops: list[dict[str, Any]] = field(default_factory=list)


class Hub:
    """Owns every moving part; :meth:`start` / :meth:`stop`."""

    def __init__(
        self,
        options: Options,
        store: Store,
        backend: StockBackend,
        *,
        mqtt_settings: MqttSettings | None,
        version: str,
        monotonic: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        tick_s: float = TICK_S,
        bind_host: str = "0.0.0.0",
        tag_timeout: float | None = None,
        rssi_window: float | None = None,
        ha_url: str | None = None,
        ha_token: str | None = None,
        client_factory: ClientFactory | None = None,
        discover_fn: DiscoverFn | None = None,
        retry_s: float = 60.0,
        probe_every_s: float = PROBE_IDLE_S,
        door_notify_after_s: float = 120.0,
        settings_url: str | None = None,
        picture_retry_delays: tuple[float, ...] = RETRY_DELAYS_S,
        picture_spacing_s: float | None = None,
        counted_idle: float | None = None,
        ha_backoff_s: float = 2.0,
        scan_idle_s: float | None = None,
        stop_timeout_s: float = STOP_TIMEOUT_S,
    ) -> None:
        """Create; call :meth:`start`."""
        door_mode = options.reading_mode == "door"
        self.door_mode = door_mode
        self.options = options
        self.store = store
        self.backend = backend
        self.version = version
        self.monotonic = monotonic
        self.wall = wall
        self.tick_s = tick_s
        self.bind_host = bind_host
        self.machine = PresenceMachine(
            PresenceConfig(
                arrive_reads=options.arrive_reads,
                arrive_window_s=options.arrive_window_s,
                depart_after_s=options.depart_after_s,
                depart_requires_door_closed=options.depart_requires_door_closed,
                depart_after_missed_sweeps=(
                    options.depart_after_missed_sweeps if door_mode else 0
                ),
                # Restart rule: no departures until 2 completed sweeps.
                min_sweeps_before_departure=2 if door_mode else 0,
            )
        )
        self.reading_config = ReadingConfig(
            open_continuous_s=options.open_continuous_s,
            open_sweep_interval_s=options.open_sweep_interval_s,
            sweep_s=options.sweep_s,
            closed_sweep_interval_s=options.closed_sweep_interval_s,
            retry_s=retry_s,
        )
        self.planner: ReadingPlanner | None = (
            ReadingPlanner(self.reading_config, monotonic()) if door_mode else None
        )
        session_kwargs: dict[str, Any] = {}
        if client_factory is not None:
            session_kwargs["client_factory"] = client_factory
        self.session = ReaderSession(
            options.reader_host,
            options.reader_tcp_port,
            connection="persistent"
            if options.reader_connection == "persistent"
            else "per_window",
            # Door mode drives the reader in command mode: enforce the antenna
            # mask and power before any inventory. (Continuous mode leaves the
            # reader in auto mode and never configures it.)
            config=ReaderConfig.of(options.reader_antennas, options.reader_power_dbm)
            if door_mode
            else None,
            clock=wall,
            **session_kwargs,
        )
        #: The "antenna settings could not be applied" notification is up.
        self._config_notified = False
        #: Dead antenna port warning (door mode; warning only).
        self.dead_ports: DeadPortMonitor | None = (
            DeadPortMonitor(options.reader_antennas) if door_mode else None
        )
        self._dead_notified: frozenset[int] = frozenset()
        #: Last arrivals/departures, newest last (web UI "recent events").
        self.recent_events: deque[dict[str, Any]] = deque(maxlen=RECENT_EVENTS)
        self.probe_every_s = probe_every_s
        #: Last time a window or probe talked to the reader (monotonic).
        self._last_contact = monotonic()
        self.activity = Activity.IDLE if door_mode else Activity.CONTINUOUS
        self.last_sweep: dict[str, Any] | None = None
        self.last_sweep_attempt: dict[str, Any] | None = None
        self.reader_id = f"ur4_{options.reader_host}:{options.reader_tcp_port}"
        self.reader_id_source = "host"
        self._discover_fn = discover_fn
        self._wake = asyncio.Event()
        self._window: asyncio.Task[WindowResult] | None = None
        self.ha_url = ha_url or SUPERVISOR_WS
        self.ha_token = ha_token
        #: Door mode, or continuous mode gating departures on the door.
        self.door_needed = door_mode or options.depart_requires_door_closed
        #: Door entity chosen in the web UI (stored in the DB); options win.
        self.door_entity_web: str | None = None
        #: Swap open/closed for the door sensor in use (stored in the DB).
        self.door_inverted = False
        self.door_source: HomeAssistantDoor | None = None
        if ha_token and self.door_needed:
            self.door_source = HomeAssistantDoor(
                options.door_entity or None,
                ha_token,
                self._on_door,
                url=self.ha_url,
                settings_url=settings_url,
                notify_after_s=door_notify_after_s,
            )
        self.worker = GrocyWorker(store, backend, clock=wall, on_change=self.mark_dirty)
        linking_kwargs: dict[str, float] = {}
        if tag_timeout is not None:
            linking_kwargs["tag_timeout"] = tag_timeout
        if rssi_window is not None:
            linking_kwargs["rssi_window"] = rssi_window
        if counted_idle is not None:
            linking_kwargs["counted_idle"] = counted_idle
        self.linking = LinkingManager(
            store,
            backend,
            publish=self._publish_link_result,
            location_id=options.grocy_location_id,
            on_linked=self._on_linked,
            on_needs_product=self.mark_dirty,
            clock=wall,
            is_no_tags=self.is_no_tags,
            **linking_kwargs,
        )
        # Kroger Restock (pictures, deliveries) needs the HA API; Unload and
        # Stock-take only need a real Grocy client.
        self.ha_api: HomeAssistantApi | None = None
        self.pictures: PictureService | None = None
        self.just_bought: JustBought | None = None
        self.ha_events: HomeAssistantEvents | None = None
        self.scans: ScanManager | None = None
        self.grocy_untagged: GrocyUntagged | None = None
        self.cold: ColdStorage | None = None
        self.best_by: BestBy | None = None
        if isinstance(backend, GrocyClient):
            if ha_token:
                self.ha_api = HomeAssistantApi(rest_url_from_ws(self.ha_url), ha_token)
            picture_kwargs: dict[str, Any] = {}
            if picture_spacing_s is not None:
                picture_kwargs["spacing_s"] = picture_spacing_s
            self.pictures = PictureService(
                backend,
                self.ha_api,
                store,
                clock=wall,
                retry_delays=picture_retry_delays,
                on_change=self.mark_dirty,
                **picture_kwargs,
            )
            self.just_bought = JustBought(
                store,
                backend,
                self.ha_api,
                self.pictures,
                location_id=options.grocy_location_id,
                clock=wall,
                on_change=self.mark_dirty,
            )
            self.cold = ColdStorage(
                store,
                backend,
                pantry_id=options.grocy_location_id,
                lookup=self.just_bought.resolver.kroger_info,
                monotonic=monotonic,
                clock=wall,
            )
            self.just_bought.cold_enabled = lambda: bool(
                self.cold and self.cold.enabled
            )
            self.just_bought.learn = self.cold.learn
            self.just_bought.location_for = self.cold.location_for
            self.best_by = BestBy(backend, clock=wall)
            self.just_bought.best_before = self.best_by.date_for
            if ha_token:
                self.ha_events = HomeAssistantEvents(
                    self.ha_url,
                    ha_token,
                    EVENT_TYPE,
                    self.just_bought.on_event,
                    on_connect=self._on_ha_events_connect,
                    extra={
                        UNTRACKED_EVENT: self.just_bought.on_untracked,
                        ORDER_UPDATE_EVENT: self.just_bought.on_order_update,
                    },
                    min_backoff=ha_backoff_s,
                )
            scan_kwargs: dict[str, Any] = {}
            if scan_idle_s is not None:
                scan_kwargs["idle_s"] = scan_idle_s
            self.scans = ScanManager(
                store,
                backend,
                self.just_bought.resolver,
                location_id=options.grocy_location_id,
                tags_present=self.tags_present,
                publish_mode=self._publish_station_mode,
                on_unload=self.just_bought.note_unload,
                unload_order=self.just_bought.unload_order,
                claim_kroger=self.just_bought.claim_unload,
                claim_delivery=self.just_bought.claim_delivery,
                location_for=self.cold.location_for,
                learn=self.cold.learn,
                best_before=self.best_by.date_for,
                on_change=self.mark_dirty,
                clock=wall,
                is_no_tags=self.skips_tags,
                **scan_kwargs,
            )
            self.scans.default_station = self.tag_station
            self.grocy_untagged = GrocyUntagged(
                backend,
                location_id=options.grocy_location_id,
                tags_present=self.tags_present,
                names=self._product_names,
                monotonic=monotonic,
                no_tags=lambda: self.no_tag_ids,
            )
            self.just_bought.no_tags = self.skip_tag_ids
        self.reader = ReaderHealth()
        self.listener: UR4UdpListener | None = None
        self.mqtt: MqttLink | None = None
        if mqtt_settings is not None:
            subs = [
                LINKING_SUB,
                HA_STATUS_TOPIC,
                RESYNC_COMMAND_TOPIC,
                SWEEP_COMMAND_TOPIC,
                PICTURES_COMMAND_TOPIC,
                UNLOAD_COMMAND_TOPIC,
            ]
            self.mqtt = MqttLink(
                mqtt_settings,
                subscriptions=subs,
                on_message=self._on_mqtt,
                on_connect=self._on_mqtt_connect,
            )
        self.last_resync: ResyncReport | None = None
        #: Button settings each station published (firmware 0.5.0), by station.
        self.station_buttons: dict[str, dict[str, Any]] = {}
        #: Grocy products set to tracking mode "No tags" (0.4.6).
        self.no_tag_ids: set[int] = set()
        #: Undo tokens for manual stock changes: token → (transaction, until, text).
        self._undo: dict[str, tuple[str, float, str]] = {}
        #: Shutdown: loops check this flag, so they end even if a cancel is lost.
        self._stopping = False
        self.stop_timeout_s = stop_timeout_s
        self._stop_deadline = 0.0
        self._stop_step = ""
        self.started_at = wall()
        self._events: asyncio.Queue[PresenceEvent | None] = asyncio.Queue()
        self._seen: dict[str, float] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._loops: list[asyncio.Task[None]] = []
        self._dirty_flag = True
        self._last_state: dict[str, Any] | None = None
        self._last_state_at = 0.0
        self._unlinked_present = 0
        self._counts: dict[str, int] = {"pending": 0, "done": 0, "failed": 0}

    # Lifecycle -----------------------------------------------------------------

    async def start(self) -> None:
        """Restore state and start every task."""
        self.door_inverted = await self.store.get_meta("door_inverted") == "1"
        if self.door_source is not None:
            self.door_source.set_inverted(self.door_inverted)
        stored_door = await self.store.get_meta("door_entity")
        if stored_door and DOOR_ENTITY_RE.fullmatch(stored_door):
            self.door_entity_web = stored_door
            if self.door_source is not None and not self.options.door_entity:
                await self.door_source.set_entity(stored_door)
        stored_id = await self.store.get_meta("reader_id")
        if stored_id:
            self.reader_id, self.reader_id_source = stored_id, "stored"
        self.no_tag_ids = set(await self.store.product_modes())
        if self.cold is not None:
            await self.cold.load()
            # Settings lists the locations even while the setting is off.
            await self.cold.refresh(force=True)
        restored = await self.store.present_epcs()
        self.machine.restore(restored, self.monotonic())
        if restored:
            if self.door_mode:
                _LOGGER.info(
                    "Restored %d tag(s) as present; none will depart until 2 "
                    "sweeps have completed",
                    len(restored),
                )
            else:
                _LOGGER.info(
                    "Restored %d tag(s) as present; none will depart for %.0f s",
                    len(restored),
                    self.options.depart_after_s,
                )
        self.worker.start()
        if self.door_mode:
            _LOGGER.info(
                "Door-driven reading: UR4 %s:%d in command mode, door %s",
                self.options.reader_host,
                self.options.reader_tcp_port,
                self._door_description(),
            )
            if self.door_entity is None:
                _LOGGER.warning(
                    "No door sensor: running in the needs-door-sensor state "
                    "(a sweep every %d s). Pick the door in the web UI → Settings "
                    "or set door_entity.",
                    self.options.closed_sweep_interval_s,
                )
            if self.ha_token is None:
                _LOGGER.warning(
                    "No Home Assistant API token: the door can't be followed and "
                    "the door picker is unavailable"
                )
            self._loops.append(
                asyncio.create_task(self._reading_loop(), name="pantry_hub.reading")
            )
        else:
            allowed = self.options.reader_source_ip
            self.listener = await UR4UdpListener.start(
                (self.bind_host, self.options.udp_port),
                callback=self._on_tag,
                allowed_sources=[allowed] if allowed else None,
            )
            _LOGGER.info(
                "Continuous reading: listening for UR4 reads on UDP %s:%d "
                "(accepting %s)",
                self.bind_host,
                self.options.udp_port,
                allowed or "any source",
            )
        if self.door_source is not None:
            self.door_source.start()
        self._spawn(self._resolve_reader_id(), "pantry_hub.reader_id")
        self._loops.append(
            asyncio.create_task(self._event_loop(), name="pantry_hub.events")
        )
        self._loops.append(
            asyncio.create_task(self._tick_loop(), name="pantry_hub.tick")
        )
        if self.options.reader_tcp_probe:
            self._loops.append(
                asyncio.create_task(self._probe_loop(), name="pantry_hub.probe")
            )
        if self.scans is not None:
            await self.scans.load()
        if self.ha_events is not None:
            self.ha_events.start()
        if self.just_bought is not None:
            self._loops.append(
                asyncio.create_task(
                    self._housekeeping_loop(), name="pantry_hub.housekeeping"
                )
            )
        if self.mqtt is not None:
            self.mqtt.start()
        await self.refresh_counts()

    async def stop(self) -> None:
        """Graceful shutdown: flush SQLite, finish the in-flight Grocy call, go offline.

        Never takes much longer than :attr:`stop_timeout_s` (10 s): if a step
        doesn't finish (a background loop that lost its cancellation, say),
        the step is logged and stop returns anyway, so Home Assistant never
        has to force-stop the app.
        """
        _LOGGER.info("Stopping Pantry Hub")
        self._stopping = True
        task = asyncio.create_task(self._stop(), name="pantry_hub.stop")
        done, _ = await asyncio.wait({task}, timeout=self.stop_timeout_s)
        if task in done:
            task.result()  # re-raise a real error
            return
        still = sorted(
            t.get_name() for t in [*self._loops, *self._tasks] if not t.done()
        )
        _LOGGER.warning(
            "Stopping took over %.0f s (at: %s; still running: %s); giving up",
            self.stop_timeout_s,
            self._stop_step,
            ", ".join(still) or "nothing",
        )

    async def _end_tasks(self, tasks: list[asyncio.Task[Any]], what: str) -> None:
        """Cancel until each task has ended; a lost cancellation is repeated.

        Waits :data:`CANCEL_RETRY_S` between cancels. Gives up (logging the
        tasks that didn't end) at the stop deadline.
        """
        loop = asyncio.get_running_loop()
        pending = {t for t in tasks if not t.done()}
        while pending:
            remaining = self._stop_deadline - loop.time()
            if remaining <= 0:
                _LOGGER.warning(
                    "%s didn't end: %s",
                    what,
                    ", ".join(sorted(t.get_name() for t in pending)),
                )
                return
            for t in pending:
                t.cancel()
            _, pending = await asyncio.wait(
                pending, timeout=min(CANCEL_RETRY_S, remaining)
            )

    async def _stop(self) -> None:
        loop = asyncio.get_running_loop()
        # Steps give up a little before stop()'s cap, so the loop that didn't
        # end is logged before stop() returns.
        self._stop_deadline = loop.time() + self.stop_timeout_s * 0.8
        self._stop_step = "reader"
        if self.listener is not None:
            await self.listener.stop()
        if self.door_source is not None:
            await self.door_source.stop()
        self._stop_step = "background loops"
        tick_tasks = [t for t in self._loops if t.get_name() != "pantry_hub.events"]
        await self._end_tasks(tick_tasks, "Background loop")
        self._stop_step = "queued arrivals/departures"
        self._events.put_nowait(None)  # drain queued arrivals/departures first
        events = [t for t in self._loops if t.get_name() == "pantry_hub.events"]
        if events:
            remaining = max(self._stop_deadline - loop.time() - 2.0, 0.1)
            await asyncio.wait(events, timeout=remaining)
            await self._end_tasks(events, "Event loop")
        self._loops.clear()
        self._stop_step = "linking, Kroger Restock, pictures"
        await self.linking.close()
        if self.ha_events is not None:
            await self.ha_events.stop()
        if self.grocy_untagged is not None:
            await self.grocy_untagged.close()
        if self.pictures is not None:
            await self.pictures.close()
        if self.ha_api is not None:
            await self.ha_api.close()
        self._stop_step = "helper tasks"
        await self._end_tasks(list(self._tasks), "Helper task")
        self._stop_step = "SQLite flush"
        await self._flush_seen()
        self._stop_step = "reader session"
        await self.session.close()
        self._stop_step = "Grocy worker"
        # The in-flight Grocy call gets what's left of the shutdown budget.
        await self.worker.stop(timeout=max(self._stop_deadline - loop.time(), 0.5))
        self._stop_step = "MQTT"
        if self.mqtt is not None:
            await self.mqtt.stop()
        self._stop_step = "done"

    def _spawn(self, coro: Coroutine[Any, Any, Any], name: str) -> None:
        task = asyncio.create_task(coro, name=name)
        self._tasks.add(task)
        task.add_done_callback(self._task_done)

    def _task_done(self, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if not task.cancelled() and task.exception() is not None:
            _LOGGER.error("Task %s failed", task.get_name(), exc_info=task.exception())

    def mark_dirty(self) -> None:
        """Ask the next tick to re-read counters and publish state."""
        self._dirty_flag = True

    # Reading -------------------------------------------------------------------

    async def _resolve_reader_id(self) -> None:
        """Reader MAC from UDP 1111 announcements (else host:port), kept in the DB."""
        if self.reader_id_source == "stored" and not self.reader_id.count(":"):
            return  # a MAC-based id is already stored
        rid, source = await reader_unique_id(
            self.options.reader_host,
            self.options.reader_tcp_port,
            discover_fn=self._discover_fn,
        )
        if source == "mac" or self.reader_id_source != "stored":
            self.reader_id, self.reader_id_source = rid, source
            await self.store.set_meta("reader_id", rid)
            _LOGGER.info("Reader unique id: %s (from %s)", rid, source)
            if self.mqtt is not None and self.mqtt.connected:
                await self.publish_discovery()

    # Door entity ---------------------------------------------------------------

    @property
    def door_entity(self) -> str | None:
        """The door entity in use: app options win over the web UI choice."""
        return self.options.door_entity or self.door_entity_web

    @property
    def door_entity_source(self) -> str | None:
        """``options``, ``web_ui`` or ``None`` (no door sensor)."""
        if self.options.door_entity:
            return "options"
        if self.door_entity_web:
            return "web_ui"
        return None

    @property
    def door_sensor_needed(self) -> bool:
        """The "needs door sensor" state: a door is needed and none is set."""
        return self.door_needed and self.door_entity is None

    def _door_description(self) -> str:
        entity, source = self.door_entity, self.door_entity_source
        if entity is None:
            return "not set (needs door sensor)"
        return f"{entity} (from {'app options' if source == 'options' else 'web UI'})"

    async def door_candidates(self) -> list[DoorCandidate]:
        """binary_sensors from Home Assistant for the picker, door-like first."""
        if not self.ha_token:
            raise ValueError("Home Assistant API not available (no token)")
        return door_candidates(await fetch_states(self.ha_token, url=self.ha_url))

    async def set_door_entity(self, entity_id: str | None) -> str:
        """Store the web UI's door choice (``None`` clears it); apply it if active."""
        entity_id = (entity_id or "").strip() or None
        if entity_id is not None and not DOOR_ENTITY_RE.fullmatch(entity_id):
            raise ValueError(f"{entity_id!r} is not a binary_sensor entity id")
        await self.store.set_meta("door_entity", entity_id or "")
        self.door_entity_web = entity_id
        _LOGGER.info("Web UI door sensor set to %s", entity_id or "none")
        if self.options.door_entity:
            self.mark_dirty()
            return (
                f"Saved {entity_id or 'no door sensor'}, but door_entity in the "
                f"app options ({self.options.door_entity}) is in use; clear it "
                "there to use this choice"
            )
        if self.door_source is not None:
            await self.door_source.set_entity(entity_id)
        self.mark_dirty()
        return f"Door sensor: {entity_id}" if entity_id else "Door sensor cleared"

    async def set_door_inverted(self, inverted: bool) -> None:
        """Store and apply the "inverted" checkbox (open ↔ closed)."""
        await self.store.set_meta("door_inverted", "1" if inverted else "0")
        self.door_inverted = inverted
        if self.door_source is not None:
            self.door_source.set_inverted(inverted)
        self.mark_dirty()

    def door_status(self) -> dict[str, Any]:
        """Live door status for the Settings page: interpreted and raw."""
        source = self.door_source
        return {
            "entity_id": self.door_entity,
            "source": self.door_entity_source,
            "inverted": self.door_inverted,
            "door": self.machine.door.value,
            "raw": source.raw_state if source else None,
            "missing": bool(source and source.missing),
            "needed": self.door_sensor_needed,
        }

    def _on_door(self, door: Door) -> None:
        """Door entity changed (open / closed / unknown)."""
        now = self.monotonic()
        self.machine.set_door(door, now)
        if self.planner is not None and self.planner.set_door(door, now):
            self._abort_window()
            self._wake.set()
        self.mark_dirty()

    def next_sweep_at(self) -> float | None:
        """Wall time of the next sweep (now if one is due or running), or None."""
        if self.planner is None:
            return None
        if self.activity is Activity.SWEEP:
            return self.wall()
        plan = self.planner.next(self.monotonic())
        if plan.activity is Activity.IDLE:
            return self.wall() + plan.duration
        if plan.activity is Activity.SWEEP:
            return self.wall()
        return None  # reading continuously: sweeps resume afterwards

    def request_sweep(self) -> bool:
        """``button.pantry_hub_sweep_now``: sweep as soon as possible."""
        if self.planner is None or self.activity is Activity.SWEEP:
            return False
        self.planner.request_sweep()
        _LOGGER.info("Sweep requested (reader is %s)", self.activity.value)
        if self.activity is Activity.CONTINUOUS:
            self._abort_window()  # sweep now; continuous resumes afterwards
        self._wake.set()
        return True

    def _abort_window(self) -> None:
        if self._window is not None and not self._window.done():
            _LOGGER.info("Aborting the current %s window", self.activity.value)
            self._window.cancel()

    def _set_activity(self, activity: Activity) -> None:
        if activity is not self.activity:
            self.activity = activity
            _LOGGER.debug("Reader activity: %s", activity.value)
            self.mark_dirty()

    async def _run_window(self, duration: float) -> tuple[WindowResult, bool]:
        """Run one window; return (result, aborted_by_hub)."""
        task = asyncio.create_task(
            self.session.run_window(duration, self._on_tag), name="pantry_hub.window"
        )
        self._window = task
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise
        finally:
            self._window = None
        self._last_contact = self.monotonic()
        if not task.cancelled():
            await self._reader_config_notice(task.result())
            if self.dead_ports is not None and self.dead_ports.saw(
                task.result().per_antenna
            ):
                await self._dead_port_notice()
        if task.cancelled():
            return WindowResult(
                False, 0, 0.0, "aborted (door change or sweep request)"
            ), True
        return task.result(), False

    async def _reader_config_notice(self, result: WindowResult) -> None:
        """Raise / dismiss "Reader antenna settings could not be applied"."""
        failed = result.end_reason == "config_failed"
        if failed == self._config_notified:
            return
        source = self.door_source
        if failed:
            message = (
                "Pantry Hub couldn't set or verify the reader's antennas "
                f"(wanted {list(self.options.reader_antennas)} at "
                f"{self.options.reader_power_dbm} dBm): {result.error}. No "
                "inventory runs until they match; it retries automatically. "
                "Check that every enabled port has an antenna connected."
            )
            if source is not None:
                self._config_notified = await source.notify(
                    READER_CONFIG_NOTIFICATION_ID,
                    "Pantry Hub: Reader antenna settings could not be applied",
                    message,
                )
            else:
                _LOGGER.error("Reader antenna settings could not be applied")
        elif source is not None:
            await source.dismiss(READER_CONFIG_NOTIFICATION_ID)
            self._config_notified = False
        self.mark_dirty()

    async def _dead_port_notice(self) -> None:
        """Raise, update or dismiss the dead-port notification (warning only)."""
        assert self.dead_ports is not None
        dead = frozenset(self.dead_ports.dead)
        if dead == self._dead_notified:
            return
        source = self.door_source
        if source is not None:
            if dead:
                ok = await source.notify(
                    DEAD_PORT_NOTIFICATION_ID,
                    "Pantry Hub: antenna gave no reads",
                    dead_port_message(dead, self.dead_ports.sweeps),
                )
            else:
                ok = await source.dismiss(DEAD_PORT_NOTIFICATION_ID)
            if not ok:
                return  # not connected: try again after the next sweep
        for port in sorted(self._dead_notified - dead):
            _LOGGER.info("Antenna on port %d reads again", port)
        self._dead_notified = dead
        self.mark_dirty()

    async def _idle(self, seconds: float) -> None:
        self._wake.clear()
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._wake.wait(), max(seconds, 0.0))

    async def _reading_loop(self) -> None:
        assert self.planner is not None
        planner = self.planner
        while True:
            try:
                plan = planner.next(self.monotonic())
                if plan.activity is Activity.IDLE:
                    self._set_activity(Activity.IDLE)
                    await self._idle_or_probe(plan.duration)
                elif plan.activity is Activity.CONTINUOUS:
                    await self._continuous(plan)
                else:
                    await self._sweep(plan)
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOGGER.exception("Error in the reading loop; retrying")
                self._set_activity(Activity.IDLE)
                await self._idle(self.reading_config.retry_s)

    async def _idle_or_probe(self, seconds: float) -> None:
        """Idle; ping the reader every ``probe_every_s`` without a window."""
        due = self._last_contact + self.probe_every_s
        now = self.monotonic()
        if now >= due:
            rtt = await self.session.probe()
            self._last_contact = self.monotonic()
            if rtt is None:
                _LOGGER.info("Idle reader check failed: %s", self.session.last_error)
            else:
                _LOGGER.debug("Idle reader check: ping %.3f s", rtt)
            self.mark_dirty()
            return
        await self._idle(min(seconds, due - now))

    async def _continuous(self, plan: Plan) -> None:
        assert self.planner is not None
        self._set_activity(Activity.CONTINUOUS)
        _LOGGER.info("Door open: reading continuously for up to %.0f s", plan.duration)
        result, aborted_by_hub = await self._run_window(plan.duration)
        self.mark_dirty()
        if result.completed:
            self.planner.continuous_done()
        elif not aborted_by_hub:
            # Reader offline: don't spin; try again after retry_s (or a door event).
            self._set_activity(Activity.IDLE)
            await self._idle(self.reading_config.retry_s)

    async def _sweep(self, plan: Plan) -> None:
        assert self.planner is not None
        self._set_activity(Activity.SWEEP)
        reason = plan.reason.value if plan.reason else "scheduled"
        _LOGGER.info("Sweep (%s) for %.0f s", reason, plan.duration)
        self.machine.start_sweep()
        present_at_start = len(self.machine.in_pantry())
        result, aborted_by_hub = await self._run_window(plan.duration)
        now = self.monotonic()
        completed = result.completed
        if completed and self.dead_ports is not None:
            newly, _ = self.dead_ports.sweep_completed(
                result.per_antenna, present_at_start
            )
            for port in sorted(newly):
                _LOGGER.warning(
                    "Antenna on port %d gave no reads in %d sweeps — check its "
                    "cable and connection",
                    port,
                    self.dead_ports.sweeps,
                )
            await self._dead_port_notice()
        for event in self.machine.finish_sweep(completed, now):
            self._events.put_nowait(event)
        self.planner.sweep_done(completed, now)
        record = {
            "at": iso(self.wall()),
            "epoch": self.wall(),
            "reason": reason,
            "completed": completed,
            "tags": result.tags,
            "error": result.error,
        }
        self.last_sweep_attempt = record
        if completed:
            self.last_sweep = record
            _LOGGER.info("Sweep done: %d tag report(s)", result.tags)
        else:
            _LOGGER.info(
                "Sweep %s; it does not count towards departures",
                "aborted" if aborted_by_hub else "failed",
            )
        self.mark_dirty()

    def _accruing(self) -> bool:
        """Whether unseen time counts now (only while reading continuously)."""
        return self.activity is Activity.CONTINUOUS

    # Tag reads -----------------------------------------------------------------

    def _on_tag(self, tag: TagRead) -> None:
        """Tag callback for UDP and TCP windows (runs in the loop; stays fast)."""
        try:
            now = self.monotonic()
            self.reader.last_traffic = now
            self.reader.last_traffic_wall = self.wall()
            self._seen[tag.epc] = self.wall()
            for event in self.machine.read(tag.epc, now):
                self._events.put_nowait(event)
            ports = self.dead_ports
            if ports is not None and tag.antenna in ports.dead:
                # A flagged port reads again: clear it now, not when the
                # (possibly 10-minute) window ends.
                ports.saw({tag.antenna: 1})
                self._spawn(self._dead_port_notice(), "pantry_hub.dead_port")
        except Exception:
            _LOGGER.exception("Error handling a read of %s", tag.epc)

    async def _event_loop(self) -> None:
        while True:
            event = await self._events.get()
            try:
                if event is None:
                    if self._events.empty():
                        return
                    continue
                await self._handle_event(event)
            except Exception:
                _LOGGER.exception("Error handling %s", event)
            finally:
                self._events.task_done()

    async def drain_events(self) -> None:
        """Wait until every queued arrival/departure has been fully handled."""
        await self._events.join()

    async def _handle_event(self, event: PresenceEvent) -> None:
        now = self.wall()
        if event.kind == "arrived":
            link = await self.store.get_link(event.epc)
            best_before = (
                best_before_for(link, now, self._chosen_best_by(link.product_id))
                if link
                else None
            )
            res = await self.store.apply_arrival(
                event.epc,
                now,
                self.options.grocy_location_id,
                best_before,
                no_tags=self.no_tag_ids,
            )
            if res.conflict and res.link is not None:
                _LOGGER.warning(
                    "Tag %s is linked to %s, which is set to No tags: not counted",
                    event.epc,
                    res.link.product_name,
                )
            if res.add_op_id is not None:
                self.worker.wake()
            product = res.link.product_name if res.link else None
            _LOGGER.info(
                "Arrived: %s (%s)", event.epc, product or "unlinked; no Grocy change"
            )
            await self._publish_event("arrived", event.epc, res.link)
            if res.matched_booked and res.link is not None:
                self._on_booked_match(res.link)
        else:
            dep = await self.store.apply_departure(
                event.epc, now, no_tags=self.no_tag_ids
            )
            if dep.consume_op_id is not None:
                self.worker.wake()
            product = dep.add_op.product_name if dep.add_op else None
            _LOGGER.info("Departed: %s (%s)", event.epc, product or "no Grocy change")
            link = dep.link
            if link is None and dep.add_op is not None:
                link = Link(
                    epc=event.epc,
                    product_id=dep.add_op.product_id,
                    product_name=dep.add_op.product_name,
                    linked_at=0.0,
                )
            await self._publish_event("departed", event.epc, link)
        self.mark_dirty()

    async def _publish_event(self, kind: str, epc: str, link: Link | None) -> None:
        self.recent_events.append(
            {
                "kind": kind,
                "epc": epc,
                "product": link.product_name if link else None,
                "product_id": link.product_id if link else None,
                "at": self.wall(),
            }
        )
        if self.mqtt is None:
            return
        payload = {
            "event_type": kind,
            "epc": epc,
            "product": link.product_name if link else None,
            "product_id": link.product_id if link else None,
            "linked": link is not None,
            "ts": round(self.wall(), 3),
        }
        await self.mqtt.publish(EVENTS_TOPIC, json.dumps(payload), qos=1)

    # Timers --------------------------------------------------------------------

    async def _tick_loop(self) -> None:
        last_touch = self.monotonic()
        while not self._stopping:
            await asyncio.sleep(self.tick_s)
            try:
                now = self.monotonic()
                self._track_reader_traffic(now)
                for event in self.machine.tick(now, accrue=self._accruing()):
                    self._events.put_nowait(event)
                if now - last_touch >= TOUCH_EVERY_S:
                    last_touch = now
                    await self._flush_seen()
                if self.scans is not None:
                    await self.scans.check_idle()
                await self.publish_state()
            except Exception:
                _LOGGER.exception("Error in the hub timer")

    async def _housekeeping_loop(self) -> None:
        while not self._stopping:
            try:
                if self.just_bought is not None:
                    await self.just_bought.housekeeping()
                if self.cold is not None and self.cold.enabled:
                    await self.cold.refresh()
                if self.pictures is not None and self.pictures.available is None:
                    await self.pictures.refresh_available()
            except Exception:
                _LOGGER.exception("Error in Just bought housekeeping")
            await asyncio.sleep(HOUSEKEEPING_S)

    def _track_reader_traffic(self, now: float) -> None:
        if self.listener is None:
            return
        stats = self.listener.stats
        frames = stats.frames + stats.bad_frames
        if frames != self.reader.seen_frames:
            self.reader.seen_frames = frames
            self.reader.last_traffic = now
            self.reader.last_traffic_wall = self.wall()

    async def _flush_seen(self) -> None:
        seen, self._seen = self._seen, {}
        await self.store.touch(seen)

    async def _probe_loop(self) -> None:
        while True:
            try:
                async with UR4Client(self.options.reader_host, timeout=5) as client:
                    self.reader.probe_version = await client.get_version()
                self.reader.last_probe_ok = self.monotonic()
                self.reader.probe_error = None
            except (ChainwayError, OSError) as err:
                self.reader.probe_error = str(err) or type(err).__name__
                _LOGGER.debug("Reader TCP probe failed: %s", err)
            await asyncio.sleep(PROBE_EVERY_S)

    def reader_online(self) -> bool:
        """Door mode: the last window/check reached the reader.

        Continuous mode: UDP traffic (or a TCP probe answer) within
        ``reader_offline_after_s``.
        """
        if self.door_mode:
            return bool(self.session.online)
        now = self.monotonic()
        limit = self.options.reader_offline_after_s
        for ts in (self.reader.last_traffic, self.reader.last_probe_ok):
            if ts is not None and now - ts <= limit:
                return True
        return False

    # State ---------------------------------------------------------------------

    async def refresh_counts(self) -> None:
        """Re-read counters that live in SQLite."""
        self._counts = await self.store.counts()
        in_pantry = set(self.machine.in_pantry())
        self._unlinked_present = sum(
            1 for u in await self.store.unlinked() if u.epc in in_pantry
        )

    def state(self) -> dict[str, Any]:
        """Everything the HA entities show."""
        stats = self.listener.stats if self.listener else None
        return {
            "reader_online": self.reader_online(),
            "reader": {
                "last_datagram": iso(self.reader.last_traffic_wall)
                if self.reader.last_traffic_wall
                else None,
                "datagrams": stats.datagrams if stats else 0,
                "tags": stats.tags if stats else 0,
                "bad_frames": stats.bad_frames if stats else 0,
                "dropped_sources": stats.dropped_sources if stats else 0,
                "probe_version": self.reader.probe_version,
                "probe_error": self.reader.probe_error,
            },
            "present_tags": len(self.machine.in_pantry()),
            "unload": bool(
                self.scans is not None
                and self.scans.session is not None
                and self.scans.session.mode == "unload"
            ),
            "unlinked_tags": self._unlinked_present,
            "grocy_queue": self._counts.get("pending", 0),
            "grocy": {
                "online": self.worker.grocy_ok,
                "failed": self._counts.get("failed", 0),
                "review": self._counts.get("review", 0),
                "last_error": self.worker.last_error,
            },
            "door": self.machine.door.value,
            "activity": self.activity.value,
            "last_sweep": self.last_sweep["at"] if self.last_sweep else None,
            "reading": {
                "mode": self.options.reading_mode,
                "door": self.machine.door.value,
                "door_entity": self.door_entity,
                "door_entity_source": self.door_entity_source,
                "door_sensor_needed": self.door_sensor_needed,
                "door_inverted": self.door_inverted,
                "door_raw": self.door_source.raw_state if self.door_source else None,
                "door_unavailable_notified": bool(
                    self.door_source and self.door_source.notified
                ),
                "sweeps_completed": self.machine.sweeps_completed,
                "sweeps_aborted": self.machine.sweeps_aborted,
                "departures_allowed": self.machine.departures_allowed,
                "last_sweep": self.last_sweep,
                "last_attempt": self.last_sweep_attempt,
                "reader_id": self.reader_id,
                "reader_connection": self.session.connection,
                "antennas_enabled": self.session.antennas_enabled,
                "reader_power_dbm": self.session.power_dbm,
                "config_applied": iso(self.session.config_applied)
                if self.session.config_applied
                else None,
                "last_config_error": self.session.last_config_error,
                "per_port_reads_last_sweep": {
                    str(port): n for port, n in self.dead_ports.last_sweep.items()
                }
                if self.dead_ports is not None
                else None,
                "dead_ports": sorted(self.dead_ports.dead)
                if self.dead_ports is not None
                else [],
                "reader_error": self.session.last_error if self.door_mode else None,
            },
        }

    async def publish_state(self, force: bool = False) -> None:
        """Publish retained state when it changed (or every minute)."""
        if self._dirty_flag:
            self._dirty_flag = False
            await self.refresh_counts()
        state = self.state()
        key = _significant(state)
        now = self.monotonic()
        # Traffic counters change with every datagram; on their own they are
        # republished once a minute, not every tick (keeps MQTT and the HA
        # recorder quiet while tags are being read continuously).
        if (
            not force
            and key == self._last_state
            and now - self._last_state_at < STATE_EVERY_S
        ):
            return
        self._last_state = key
        self._last_state_at = now
        if self.mqtt is not None:
            await self.mqtt.publish(
                STATE_TOPIC, json.dumps(state), retain=True, queue=False
            )

    # MQTT ----------------------------------------------------------------------

    async def _on_mqtt_connect(self) -> None:
        await self.publish_discovery()

    async def publish_discovery(self) -> None:
        """(Re)publish discovery plus retained state."""
        if self.mqtt is None:
            return
        await self.mqtt.publish(
            DISCOVERY_TOPIC,
            json.dumps(discovery_payload(self.version, self.reader_id)),
            retain=True,
            qos=1,
            queue=False,
        )
        await self.publish_state(force=True)
        if self.linking.last_link is not None:
            await self._publish_last_link(self.linking.last_link)

    async def _on_mqtt(self, topic: str, payload: bytes) -> None:
        parts = topic.split("/")
        if len(parts) == 4 and parts[0] == "pantry_hub" and parts[1] == "linking":
            station, kind = parts[2], parts[3]
            if kind == "barcode":
                await self.linking.handle_barcode(station, payload)
            elif kind == "tag":
                await self.linking.handle_tag(station, payload)
            elif kind == "scan":
                await self._station_scan(station, payload)
            elif kind == "buttons" and STATION_ID_RE.fullmatch(station):
                self._station_buttons(station, payload)
            elif kind == "print_instructions" and STATION_ID_RE.fullmatch(station):
                self._spawn(
                    self._print_quietly(station, payload),
                    "pantry_hub.print_instructions",
                )
            elif (
                kind == "mode_state"
                and self.scans is not None
                and STATION_ID_RE.fullmatch(station)
            ):
                self.linking.last_station = station
                await self.scans.on_station_mode(station, payload)
            return  # our own result / start / mode messages come back here too
        if topic == PICTURES_COMMAND_TOPIC:
            message = self.fetch_missing_pictures()
            _LOGGER.info("Fetch missing pictures (MQTT): %s", message)
            return
        if topic == HA_STATUS_TOPIC:
            if payload.strip().lower() == b"online":
                _LOGGER.info("Home Assistant came online; republishing discovery")
                await self.publish_discovery()
            return
        if topic == UNLOAD_COMMAND_TOPIC:
            await self._unload_switch(payload)
            return
        if topic == RESYNC_COMMAND_TOPIC:
            self._spawn(self.resync(), "pantry_hub.resync")
            return
        if topic == SWEEP_COMMAND_TOPIC:
            if not self.request_sweep():
                _LOGGER.info(
                    "Sweep now ignored (a sweep is running, or continuous mode)"
                )
            return

    async def _publish_link_result(self, station: str, result: LinkResult) -> None:
        if self.mqtt is not None:
            await self.mqtt.publish(
                linking_result_topic(station),
                json.dumps(result.payload()),
                qos=1,
                queue=False,
            )

    async def _on_linked(self, link: Link, op_id: int | None) -> None:
        if op_id is not None:
            self.worker.wake()
        if self.pictures is not None:
            self.pictures.on_link(link.product_id, link.barcode)
        await self._publish_last_link(link)
        self.mark_dirty()

    def _on_booked_match(self, link: Link) -> None:
        _LOGGER.info(
            "Tag %s: first arrival matched a %s unit already in Grocy; not added",
            link.epc,
            link.product_name,
        )
        self.recent_events.append(
            {
                "kind": "matched_booked",
                "epc": link.epc,
                "product": link.product_name,
                "product_id": link.product_id,
                "at": self.wall(),
                "note": "matched a unit already booked in Grocy; not added again",
            }
        )
        self.mark_dirty()

    # Tracking mode: RFID tags / No tags (0.4.6) -----------------------------------

    async def _unload_switch(self, payload: bytes) -> None:
        """``switch.pantry_hub_unload``: start / stop Unload (station follows)."""
        if self.scans is None:
            return
        want = payload.strip().upper()
        session = self.scans.session
        unloading = session is not None and session.mode == "unload"
        if want == b"ON" and not unloading:
            await self.scans.start("unload")
            _LOGGER.info("Unload started from Home Assistant")
        elif want == b"OFF" and unloading:
            await self.scans.stop("stopped from Home Assistant")
        self.mark_dirty()

    def is_no_tags(self, product_id: int) -> bool:
        """Whether a Grocy product is set to "No tags"."""
        return product_id in self.no_tag_ids

    def skips_tags(self, product_id: int) -> bool:
        """No tags by hand, or a fridge / freezer item while that setting is on."""
        return product_id in self.no_tag_ids or (
            self.cold is not None and self.cold.skips(product_id)
        )

    def skip_tag_ids(self) -> set[int]:
        """Every product that never waits for tags (see :meth:`skips_tags`)."""
        cold = self.cold.ids() if self.cold is not None else set()
        return self.no_tag_ids | cold

    def _chosen_best_by(self, product_id: int) -> str | None:
        return self.best_by.remembered(product_id) if self.best_by else None

    async def choose_best_by(self, product_id: int | None, best_by: str | None) -> str:
        """Best-by date for an unloaded product (web UI, 0.4.8).

        ``product_id`` None: the product of the last Unload scan.
        """
        if self.best_by is None:
            raise ValueError("Needs Grocy")
        if product_id is None:
            last = self.scans.last_result if self.scans else None
            if last is None or last.mode != "unload" or last.product_id is None:
                raise ValueError("Scan an item first")
            product_id = last.product_id
        changed = await self.best_by.choose(product_id, best_by)
        name = (await self.backend.product(product_id)).name
        self.mark_dirty()
        if best_by is None:
            return f"{name}: best-by date cleared for the next units"
        when = date.fromisoformat(self.best_by.remembered(product_id) or best_by)
        units = f"{changed} unit{'s' if changed != 1 else ''} in Grocy updated"
        return f"{name}: best by {when:%b} {when.day} ({units})"

    async def set_cold(self, on: bool) -> str:
        """Turn "Don't tag fridge and freezer items" on or off (Settings)."""
        if self.cold is None:
            raise ValueError("Needs Grocy")
        await self.cold.set_enabled(on)
        if on and self.just_bought is not None:
            await self.just_bought.match_products()
            await self.just_bought.auto_book()
        self.mark_dirty()
        if not on:
            return "Fridge and freezer items are tagged like everything else"
        n = len(self.cold.ids())
        return (
            "Fridge and freezer items won't be tagged "
            f"({n} product{'s' if n != 1 else ''} so far)"
        )

    async def set_cold_locations(self, ids: list[int] | None) -> str:
        """Choose which Grocy locations are the fridge / freezer (Settings)."""
        if self.cold is None:
            raise ValueError("Needs Grocy")
        await self.cold.set_locations(ids)
        await self.cold.refresh(force=True)
        if self.cold.enabled and self.just_bought is not None:
            await self.just_bought.auto_book()
        self.mark_dirty()
        names = [
            loc["name"]
            for loc in self.cold.locations
            if loc["id"] in self.cold.cold_locations()
        ]
        return "Fridge and freezer: " + (", ".join(names) or "none")

    async def create_for_barcode(
        self, barcode: str, name: str, location_id: int | None = None
    ) -> str:
        """Create the product from the "New barcode" prompt, then book its scans."""
        code = clean_barcode(barcode)
        name = name.strip()[:200]
        if code is None:
            raise ValueError("That isn't a product barcode")
        if not name:
            raise ValueError("Type what it is")
        if self.just_bought is None or self.scans is None:
            raise ValueError("Needs Grocy")
        resolver = self.just_bought.resolver
        product = await resolver.find(code)
        created = product is None
        if product is None:
            loc = location_id or self.options.grocy_location_id
            product = await resolver.create(code, name=name, location_id=loc)
            if self.cold is not None:
                self.cold.note_product(product.id, loc)
        result = await self.scans.book_pending(product, code)
        self.mark_dirty()
        head = f"Created {product.name}" if created else f"{product.name} is in Grocy"
        return f"{head}. {result.message}" if result is not None else head

    async def set_tracking(self, product_id: int, mode: str) -> str:
        """Switch a product between "rfid" (default) and "none" (No tags)."""
        if mode not in ("rfid", "none"):
            raise ValueError("mode must be rfid or none")
        product = await self.backend.product(product_id)
        if mode == "none":
            if product_id in self.no_tag_ids:
                return f"{product.name} is already set to No tags"
            unlinked = await self.store.set_no_tags(
                product_id, product.name, self.wall()
            )
            self.no_tag_ids.add(product_id)
            if self.just_bought is not None:
                await self.just_bought.match_products()
                await self.just_bought.auto_book()
            _LOGGER.info(
                "%s set to No tags: %d tag(s) unlinked (kept in history)",
                product.name,
                unlinked,
            )
            text = f"{product.name}: No tags"
            if unlinked:
                text += f"; {unlinked} tag{'s' if unlinked != 1 else ''} unlinked"
        else:
            await self.store.set_rfid(product_id)
            self.no_tag_ids.discard(product_id)
            _LOGGER.info("%s set to RFID tags", product.name)
            text = f"{product.name}: RFID tags"
        if self.grocy_untagged is not None:
            await self.grocy_untagged.refresh()
        self.mark_dirty()
        return text

    async def set_no_tags_bulk(self, product_ids: list[int]) -> str:
        """Bulk "Set to No tags" (Tags page)."""
        done = 0
        for pid in product_ids:
            if pid not in self.no_tag_ids:
                await self.set_tracking(pid, "none")
                done += 1
        return f"{done} product{'s' if done != 1 else ''} set to No tags"

    async def adjust_stock(self, product_id: int, op: str) -> dict[str, Any]:
        """Pantry row − / + / Used up for a No-tags product (Pantry location).

        Returns ``{message, undo}``; the undo token works for a few seconds.
        """
        if product_id not in self.no_tag_ids:
            raise ValueError("Tagged products are counted by the reader")
        if not isinstance(self.backend, GrocyClient):
            raise ValueError("Needs Grocy")
        grocy = self.backend
        product = await grocy.product(product_id)
        loc = self.options.grocy_location_id
        if op == "add":
            tid = await grocy.purchase(
                product_id, 1, location_id=loc, price=None, note="Pantry Hub: +1"
            )
            text = f"Added 1 × {product.name}"
        elif op in ("consume", "used_up"):
            pantry = sum(
                e.amount
                for e in await grocy.entries(product_id)
                if e.location_id == loc
            )
            if pantry <= 0:
                raise ValueError(f"No {product.name} in the pantry")
            amount = 1.0 if op == "consume" else pantry
            tid = await grocy.consume_amount(
                product_id,
                amount,
                location_id=loc,
                note="Pantry Hub: used" if op == "consume" else "Pantry Hub: used up",
            )
            text = (
                f"Used 1 × {product.name}"
                if op == "consume"
                else f"{product.name} used up ({amount:g})"
            )
        else:
            raise ValueError("op must be add, consume or used_up")
        if self.grocy_untagged is not None:
            await self.grocy_untagged.refresh()
        self.mark_dirty()
        token = ""
        if tid:
            token = secrets.token_urlsafe(8)
            now = self.monotonic()
            self._undo = {k: v for k, v in self._undo.items() if v[1] > now}
            self._undo[token] = (tid, now + UNDO_S, text)
        return {"message": text, "undo": token}

    async def undo_stock(self, token: str) -> str:
        """Undo a manual stock change (Grocy undoes its transaction)."""
        entry = self._undo.pop(token, None)
        if entry is None or entry[1] < self.monotonic():
            raise ValueError("Too late to undo")
        if not isinstance(self.backend, GrocyClient):
            raise ValueError("Needs Grocy")
        await self.backend.undo_transaction(entry[0])
        if self.grocy_untagged is not None:
            await self.grocy_untagged.refresh()
        self.mark_dirty()
        return f"Undone: {entry[2]}"

    # Unload / Stock-take --------------------------------------------------------

    async def tags_present(self) -> dict[int, int]:
        """Linked tags in the pantry now, per Grocy product."""
        present = set(self.machine.in_pantry())
        out: dict[int, int] = {}
        for link in await self.store.links():
            if link.epc in present:
                out[link.product_id] = out.get(link.product_id, 0) + 1
        return out

    async def _product_names(self, ids: list[int]) -> dict[int, str]:
        names = {lk.product_id: lk.product_name for lk in await self.store.links()}
        for pid in ids:
            if pid not in names:
                try:
                    names[pid] = (await self.backend.product(pid)).name
                except GrocyError:
                    continue
        return names

    async def _publish_station_mode(
        self, station: str, payload: dict[str, Any]
    ) -> None:
        if self.mqtt is not None:
            await self.mqtt.publish(
                linking_mode_topic(station), json.dumps(payload), qos=1, queue=False
            )

    async def _station_scan(self, station: str, payload: bytes) -> None:
        if self.scans is None or not STATION_ID_RE.fullmatch(station):
            return
        self.linking.last_station = station
        try:
            data = json.loads(payload)
        except UnicodeDecodeError, ValueError:
            data = None
        if not isinstance(data, dict):
            data = {}
        mode = data.get("mode") if isinstance(data.get("mode"), str) else None
        result = await self.scans.scan(data.get("barcode"), mode, source=station)
        if self.mqtt is not None:
            await self.mqtt.publish(
                linking_result_topic(station),
                json.dumps(result.payload()),
                qos=1,
                queue=False,
            )
        if self.grocy_untagged is not None:
            self.grocy_untagged.invalidate()

    async def tag_stocktake(self, product_id: int) -> str:
        """Tag N for a stock-take row (counted session, booked units matched)."""
        if self.scans is None:
            raise ValueError("Stock-take needs Grocy")
        count = self.scans.tag_count(product_id)
        product = await self.backend.product(product_id)
        station = self.tag_station()
        scans = self.scans

        async def each(link: Link) -> None:
            await scans.tagged_one(product_id)

        await self._start_counted(station, product, count, each)
        return f"Tap each {product.name} on the {station} station ({count} to tag)"

    async def tag_grocy_stock(self, product_id: int) -> str:
        """Tag them for Grocy-only stock: links are "already in stock"."""
        if self.grocy_untagged is None:
            raise ValueError("Needs Grocy")
        if self.is_no_tags(product_id):
            raise ValueError("That product is set to No tags")
        await self.grocy_untagged.refresh()
        count = self.grocy_untagged.count(product_id)
        if count < 1:
            raise ValueError("Every unit Grocy has is tagged")
        product = await self.backend.product(product_id)
        station = self.tag_station()
        untagged = self.grocy_untagged

        async def each(link: Link) -> None:
            untagged.invalidate()

        # Like a stock-take: the units Grocy has become an allowance that the
        # first arrivals of these tags use up (topped up, not added, so
        # pressing Tag them twice doesn't double it).
        await self.store.add_allowance(
            product_id, count, self.wall(), "grocy", top_up=True
        )
        await self._start_counted(station, product, count, each)
        return f"Tap each {product.name} on the {station} station ({count} to tag)"

    async def _start_counted(
        self,
        station: str,
        product: Product,
        count: int,
        each: Callable[[Link], Coroutine[Any, Any, None]],
        *,
        in_stock: bool = False,
    ) -> None:
        barcode = await self.backend.first_barcode(product.id) or ""  # type: ignore[attr-defined]
        await self.linking.start_counted(
            station, product, barcode, count, on_each=each, in_stock=in_stock
        )
        if self.mqtt is not None:
            await self.mqtt.publish(
                linking_start_topic(station),
                json.dumps({"barcode": barcode, "count": count}),
                qos=1,
                queue=False,
            )
        self.mark_dirty()

    # Kroger Restock ------------------------------------------------------------

    async def _on_ha_events_connect(self) -> None:
        if self.just_bought is not None:
            await self.just_bought.catch_up()

    def fetch_missing_pictures(self) -> str:
        """Start the picture backfill (web UI / MQTT); return a message."""
        if self.pictures is None or self.ha_api is None:
            return "Product pictures need Kroger Restock and the Home Assistant API"
        self._spawn(self._backfill(), "pantry_hub.picture_backfill_start")
        return "Fetching missing pictures"

    async def _backfill(self) -> None:
        assert self.pictures is not None
        products = await self.store.linked_products()
        for row in await self.store.received(include_done=True):
            if row.grocy_product_id is not None:
                products.setdefault(row.grocy_product_id, row.grocy_barcode)
        if not self.pictures.start_backfill(products):
            _LOGGER.info("Picture backfill already running")

    # Scanner buttons (firmware 0.5.0) -------------------------------------------

    def _station_buttons(self, station: str, payload: bytes) -> None:
        if not payload:
            self.station_buttons.pop(station, None)  # retained message cleared
        else:
            settings = buttons.parse_settings(payload)
            if settings is None:
                _LOGGER.warning("Ignoring bad button settings from %s", station)
                return
            self.station_buttons[station] = settings
        self.mark_dirty()

    def buttons_station(self) -> str:
        """Station the Scanner buttons page shows (the one used last, else any)."""
        last = self.linking.last_station
        if last and last in self.station_buttons:
            return last
        if self.station_buttons:
            return sorted(self.station_buttons)[0]
        return self.tag_station()

    async def _buttons_command(
        self, station: str, kind: str, body: dict[str, Any]
    ) -> None:
        if self.mqtt is None:
            raise ValueError("MQTT isn't connected")
        if not STATION_ID_RE.fullmatch(station):
            raise ValueError("unknown station")
        await self.mqtt.publish(
            f"pantry_hub/linking/{station}/buttons/{kind}",
            json.dumps(body),
            qos=1,
            queue=False,
        )

    async def set_button(self, gesture: str, action: str) -> str:
        """Set one gesture's action on the station (it republishes the settings)."""
        if gesture not in buttons.GESTURE_KEYS or action not in buttons.ACTION_KEYS:
            raise ValueError("unknown gesture or action")
        station = self.buttons_station()
        await self._buttons_command(station, "set", {gesture: action})
        current = self.station_buttons.get(station)
        if current is not None:
            current[gesture] = action  # until the station's own message arrives
            self.mark_dirty()
        g = next(x for x in buttons.GESTURES if x.key == gesture)
        a = next(x for x in buttons.ACTIONS if x.key == action)
        return f"{g.label}: {a.label}"

    async def set_hold_times(self, short_s: float, long_s: float) -> str:
        """Set the short / long hold thresholds (long > short + 1 s)."""
        short_s, long_s = buttons.hold_times(short_s, long_s)
        station = self.buttons_station()
        await self._buttons_command(
            station, "set", {"short_hold_s": short_s, "long_hold_s": long_s}
        )
        current = self.station_buttons.get(station)
        if current is not None:
            current.update(short_hold_s=short_s, long_hold_s=long_s)
            self.mark_dirty()
        return f"Short hold {short_s:g} s, long hold {long_s:g} s"

    async def reset_buttons(self) -> str:
        """Back to the default actions and hold times."""
        await self._buttons_command(self.buttons_station(), "set", {"reset": True})
        return "Buttons reset to defaults"

    async def try_button(self, gesture: str) -> str:
        """Run a gesture's action once on the station ("Try it")."""
        if gesture not in buttons.GESTURE_KEYS:
            raise ValueError("unknown gesture")
        station = self.buttons_station()
        await self._buttons_command(station, "run", {"gesture": gesture})
        settings = self.station_buttons.get(station) or buttons.DEFAULTS
        a = next(x for x in buttons.ACTIONS if x.key == settings[gesture])
        return f"Sent to the scanner: {a.label}"

    async def print_action(self) -> str:
        """Home Assistant action that prints the instructions."""
        return (
            await self.store.get_meta("print_text_action")
            or buttons.DEFAULT_PRINT_ACTION
        )

    async def set_print_action(self, action: str) -> str:
        """Choose the Home Assistant print action (domain.action, takes ``text``)."""
        action = action.strip() or buttons.DEFAULT_PRINT_ACTION
        domain, _, name = action.partition(".")
        if (
            not domain
            or not name
            or not all(part.replace("_", "").isalnum() for part in (domain, name))
        ):
            raise ValueError("Write it as domain.action, e.g. tiny_press.print_text")
        await self.store.set_meta("print_text_action", action)
        self.mark_dirty()
        return f"Instructions print with {action}"

    async def print_instructions(self, station: str, payload: bytes = b"") -> str:
        """Print the how-to sheet built from the station's current buttons.

        Asked by the station ("Print instructions"), by Home Assistant's
        ``script.print_kroger_scanner_instructions`` (an MQTT publish) or by
        the page. The settings in the message win over the retained copy.
        """
        settings = (buttons.parse_settings(payload) if payload.strip() else None) or (
            self.station_buttons.get(station)
        )
        title, text = buttons.instructions(settings)
        action = await self.print_action()
        if self.ha_api is None:
            _LOGGER.warning("Can't print the instructions: no Home Assistant access")
            raise ValueError("Needs Home Assistant access")
        domain, _, name = action.partition(".")
        try:
            await self.ha_api.call_action(
                domain, name, {"title": title, "text": text, "size": "normal"}
            )
        except HomeAssistantApiError as err:
            _LOGGER.warning("Printing the instructions with %s failed: %s", action, err)
            raise ValueError(f"{action} failed: {err}") from err
        _LOGGER.info("Printed the scanner instructions (%s, %s)", station, action)
        return "Printing the instructions"

    async def _print_quietly(self, station: str, payload: bytes) -> None:
        with contextlib.suppress(ValueError):  # logged
            await self.print_instructions(station, payload)

    def tag_station(self) -> str:
        """Station a "Tag them" session goes to: the one used last."""
        return self.linking.last_station or DEFAULT_STATION

    async def tag_received(self, row_id: int) -> str:
        """Start "Tag them" for a Just bought row; return a message."""
        if self.just_bought is None:
            raise ValueError("Kroger Restock is not available")
        station = self.tag_station()
        jb = self.just_bought

        async def start(barcode: str, product: Product, row: Received) -> None:
            async def each(link: Link) -> None:
                await jb.tagged_one(row.id, link)

            await self.linking.start_counted(
                station, product, barcode, row.to_tag, on_each=each
            )
            if self.mqtt is not None:
                await self.mqtt.publish(
                    linking_start_topic(station),
                    json.dumps({"barcode": barcode, "count": row.to_tag}),
                    qos=1,
                    queue=False,
                )

        product = await jb.tag(row_id, start)
        self.mark_dirty()
        return f"Tap each {product.name} on the {station} station"

    async def skip_received(
        self, row_id: int, *, add_stock: bool, never_tag: bool = False
    ) -> str:
        """Not tagging a Just bought row; "Never tag this product" sets No tags."""
        if self.just_bought is None:
            raise ValueError("Kroger Restock is not available")
        jb = self.just_bought
        if not never_tag:
            return await jb.not_tagging(row_id, add_stock=add_stock)
        row = await self.store.get_received(row_id)
        if row is None or row.done_at is not None:
            raise ValueError("That item is no longer in Just bought")
        product = await jb.product_for(row)
        # This row first (as asked), then the mode: switching books the
        # product's other open deliveries and clears the allowance just made.
        message = await jb.not_tagging(row_id, add_stock=add_stock)
        await self.set_tracking(product.id, "none")
        return message + " · set to No tags"

    async def _publish_last_link(self, link: Link) -> None:
        if self.mqtt is None:
            return
        payload = {
            "product": link.product_name,
            "product_id": link.product_id,
            "epc": link.epc,
            "barcode": link.barcode,
            "station": link.station,
            "linked_at": iso(link.linked_at),
        }
        await self.mqtt.publish(
            LAST_LINK_TOPIC, json.dumps(payload), retain=True, qos=1
        )

    # Web UI actions ------------------------------------------------------------

    async def unlink(self, epc: str) -> bool:
        """Remove a link (does not touch Grocy stock)."""
        removed = await self.store.delete_link(epc)
        self.mark_dirty()
        return removed

    async def relink(
        self,
        epc: str,
        *,
        barcode: str = "",
        product_id: int = 0,
        in_stock: bool = False,
    ) -> Link:
        """Link ``epc`` to a product by barcode or Grocy product id (web UI).

        ``in_stock``: Grocy already counts this unit; skip the add of the
        current (or next) arrival.
        """
        if barcode:
            product = await self.backend.product_by_barcode(barcode)
            if product is None:
                raise GrocyError(f"Grocy has no product with barcode {barcode}")
        elif product_id:
            product = await self.backend.product(product_id)
        else:
            raise ValueError("give a barcode or a Grocy product id")
        if self.is_no_tags(product.id):
            raise ValueError(
                f"{product.name} is set to No tags; switch it to RFID tags in "
                "Settings to link a tag"
            )
        link = Link(
            epc=epc,
            product_id=product.id,
            product_name=product.name,
            linked_at=self.wall(),
            barcode=barcode or None,
            default_best_before_days=product.default_best_before_days,
            station="web",
        )
        op_id = await self.store.replace_link(
            link,
            location_id=self.options.grocy_location_id,
            best_before=best_before_for(
                link, self.wall(), self._chosen_best_by(product.id)
            ),
            in_stock=in_stock,
        )
        self.linking.last_link = link
        await self._on_linked(link, op_id)
        return link

    async def resync(self) -> ResyncReport:
        """Compare present linked tags with Grocy stock per product. Report only."""
        now = self.wall()
        links = await self.store.links()
        names = {lk.product_id: lk.product_name for lk in links}
        by_epc = {lk.epc: lk.product_id for lk in links}
        present: dict[int, int] = dict.fromkeys(names, 0)
        for epc in self.machine.in_pantry():
            pid = by_epc.get(epc)
            if pid is not None:
                present[pid] += 1
        report = ResyncReport(checked_at=now, checked=len(present))
        report.review_ops = [
            {
                "op_id": op.id,
                "product_id": op.product_id,
                "product": op.product_name,
                "epc": op.epc,
                "note": "consume may not have reached Grocy",
            }
            for op in await self.store.ops("failed", limit=500)
            if op.needs_review
        ]
        try:
            for pid in sorted(present):
                entries = await self.backend.entries(pid)
                amount = sum(
                    e.amount
                    for e in entries
                    if e.location_id == self.options.grocy_location_id
                )
                if amount != present[pid]:
                    report.differences.append(
                        {
                            "product_id": pid,
                            "product": names[pid],
                            "present_tags": present[pid],
                            "grocy_amount": amount,
                        }
                    )
        except GrocyError as err:
            report.error = str(err)
            _LOGGER.warning("Resync could not finish: %s", err)
        self.last_resync = report
        _LOGGER.info(
            "Resync: %d product(s) checked, %d difference(s)",
            report.checked,
            len(report.differences),
        )
        if self.mqtt is not None:
            await self.mqtt.publish(
                RESYNC_RESULT_TOPIC,
                json.dumps(
                    {
                        "checked_at": iso(now),
                        "checked": report.checked,
                        "pending_ops": self._counts.get("pending", 0),
                        "differences": report.differences,
                        "review_ops": report.review_ops,
                        "error": report.error,
                    }
                ),
                retain=True,
                qos=1,
            )
        return report
