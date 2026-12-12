"""ESPHome microphones (ATOM Echo, Home Assistant Voice) streaming over UDP.

The device sends raw 16 kHz mono signed 16-bit PCM to the app's UDP port,
but only while its "Cough Tracker stream" switch is on. The app turns that
switch on when a room starts listening and off when it stops, so audio only
crosses the network while the room's conditions hold.

A device is matched to its room by address: right after the app turns a
room's switch on, the first packets from an address no other room is using
belong to that room. Rooms open one at a time, so two rooms starting
together can't swap. Packets from anywhere else are dropped unread.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
import contextlib
import logging

import numpy as np
import numpy.typing as npt

from .audio import StreamError
from .classifier import HOP, WINDOW, pcm_to_float

_LOGGER = logging.getLogger(__name__)

MIC_PORT = 41200
#: How long a device has to start sending after its switch is turned on.
FIRST_PACKET_S = 15.0
#: No packets for this long means the device stopped (Wi-Fi, power).
READ_TIMEOUT_S = 15.0
#: Cap on audio queued per room (about 8 s): a stall drops old audio.
MAX_QUEUED = 250

SwitchCall = Callable[[str, bool], Awaitable[None]]


class MicStream:
    """One room's open stream: queued PCM packets from its device."""

    def __init__(self, room: str) -> None:
        """Create for ``room`` (used in log lines)."""
        self.room = room
        self.address: str | None = None
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(MAX_QUEUED)
        self.bound = asyncio.Event()

    def feed(self, data: bytes) -> None:
        """Queue one packet, dropping the oldest when full."""
        if self.queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self.queue.get_nowait()
        self.queue.put_nowait(data)

    async def windows(
        self, read_timeout: float = READ_TIMEOUT_S
    ) -> AsyncIterator[npt.NDArray[np.float32]]:
        """Yield ``WINDOW``-sample windows every ``HOP`` samples."""
        buf = np.zeros(0, dtype=np.float32)
        odd = b""
        since = 0
        while True:
            try:
                data = await asyncio.wait_for(self.queue.get(), read_timeout)
            except TimeoutError as err:
                raise StreamError(
                    f"microphone sent nothing for {read_timeout:.0f} s"
                ) from err
            data = odd + data
            cut = len(data) - len(data) % 2
            odd = data[cut:]
            samples = pcm_to_float(data[:cut])
            buf = np.concatenate([buf, samples])
            since += len(samples)
            if len(buf) > WINDOW:
                buf = buf[-WINDOW:]
            if len(buf) >= WINDOW and since >= HOP:
                since = min(since - HOP, HOP)
                yield buf.copy()


class MicServer(asyncio.DatagramProtocol):
    """The app's UDP port; hands each device's packets to its room."""

    def __init__(self, set_switch: SwitchCall) -> None:
        """``set_switch(entity_id, on)`` turns a device's stream switch."""
        self.set_switch = set_switch
        self._by_address: dict[str, MicStream] = {}
        self._pending: MicStream | None = None
        self._open_lock = asyncio.Lock()
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self, port: int = MIC_PORT, host: str = "0.0.0.0") -> None:
        """Listen for devices."""
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(
            lambda: self, local_addr=(host, port)
        )
        self._transport = transport
        _LOGGER.info("Listening for microphones on UDP port %d", port)

    def close(self) -> None:
        """Stop listening."""
        if self._transport is not None:
            self._transport.close()

    def datagram_received(self, data: bytes, addr: tuple[str | object, int]) -> None:
        """Route a packet by its sender's address (unknown senders dropped)."""
        address = str(addr[0])
        stream = self._by_address.get(address)
        if stream is None and self._pending is not None:
            stream = self._pending
            stream.address = address
            self._by_address[address] = stream
            self._pending = None
            stream.bound.set()
            _LOGGER.info("%s: microphone found", stream.room)
        if stream is not None:
            stream.feed(data)

    async def open(
        self, room: str, switch: str, first_packet: float = FIRST_PACKET_S
    ) -> MicStream:
        """Turn the room's device on and wait until its packets arrive."""
        async with self._open_lock:
            stream = MicStream(room)
            # Off first: a device left on (app restart) is matched afresh.
            with contextlib.suppress(Exception):
                await self.set_switch(switch, False)
            self._pending = stream
            try:
                await self.set_switch(switch, True)
                await asyncio.wait_for(stream.bound.wait(), first_packet)
            except TimeoutError as err:
                raise StreamError(
                    f"no audio from {switch} within {first_packet:.0f} s"
                    " (is the device online and on this network?)"
                ) from err
            except Exception as err:
                raise StreamError(f"couldn't turn on {switch}: {err}") from err
            finally:
                if self._pending is stream:
                    self._pending = None
            return stream

    async def release(self, stream: MicStream, switch: str) -> None:
        """Turn the device off and forget its address."""
        if stream.address is not None:
            self._by_address.pop(stream.address, None)
        with contextlib.suppress(Exception):
            await self.set_switch(switch, False)


async def mic_windows(
    server: MicServer, room: str, switch: str
) -> AsyncGenerator[npt.NDArray[np.float32]]:
    """Open the room's microphone, yield windows, switch it off when done."""
    stream = await server.open(room, switch)
    try:
        async for window in stream.windows():
            yield window
    finally:
        await server.release(stream, switch)
