import asyncio
import socket

import numpy as np
import pytest

from cough_tracker.audio import StreamError
from cough_tracker.classifier import HOP, WINDOW
from cough_tracker.mic import MicServer, mic_windows


class Switches:
    def __init__(self) -> None:
        self.calls: list[tuple[str, bool]] = []
        self.on_turn_on: dict[str, list[tuple[bytes, str]]] = {}
        self.server: MicServer | None = None

    async def __call__(self, entity_id: str, on: bool) -> None:
        self.calls.append((entity_id, on))
        if on and self.server is not None:
            for data, addr in self.on_turn_on.get(entity_id, []):
                self.server.datagram_received(data, (addr, 5000))


def pcm(n: int, value: int = 1000) -> bytes:
    return np.full(n, value, dtype="<i2").tobytes()


async def test_device_is_matched_to_the_room_that_switched_it_on() -> None:
    sw = Switches()
    server = MicServer(sw)
    sw.server = server
    sw.on_turn_on["switch.a"] = [(pcm(100), "10.0.0.5")]
    stream = await server.open("A", "switch.a", first_packet=1)
    assert stream.address == "10.0.0.5"
    assert sw.calls == [("switch.a", False), ("switch.a", True)]
    # A stranger's packets are dropped; the room's own are queued.
    server.datagram_received(pcm(50), ("10.0.0.9", 5000))
    server.datagram_received(pcm(50), ("10.0.0.5", 5000))
    assert stream.queue.qsize() == 2
    await server.release(stream, "switch.a")
    assert sw.calls[-1] == ("switch.a", False)
    server.datagram_received(pcm(50), ("10.0.0.5", 5000))
    assert stream.queue.qsize() == 2


async def test_two_rooms_get_their_own_devices() -> None:
    sw = Switches()
    server = MicServer(sw)
    sw.server = server
    sw.on_turn_on["switch.a"] = [(pcm(10), "10.0.0.5")]
    sw.on_turn_on["switch.b"] = [(pcm(10), "10.0.0.6")]
    a, b = await asyncio.gather(
        server.open("A", "switch.a", first_packet=1),
        server.open("B", "switch.b", first_packet=1),
    )
    assert (a.address, b.address) == ("10.0.0.5", "10.0.0.6")


async def test_silent_device_is_a_stream_error() -> None:
    sw = Switches()
    server = MicServer(sw)
    with pytest.raises(StreamError, match=r"no audio from switch\.a"):
        await server.open("A", "switch.a", first_packet=0.05)
    assert server._pending is None


async def test_windows_from_odd_sized_packets() -> None:
    sw = Switches()
    server = MicServer(sw)
    sw.server = server
    sw.on_turn_on["switch.a"] = [(pcm(1)[:1], "10.0.0.5")]  # half a sample
    gen = mic_windows(server, "A", "switch.a")
    task = asyncio.ensure_future(gen.__anext__())
    await asyncio.sleep(0.01)
    data = pcm(WINDOW + HOP, 16384)
    for i in range(0, len(data), 513):  # odd chunk sizes
        server.datagram_received(data[i : i + 513], ("10.0.0.5", 5000))
    first = await asyncio.wait_for(task, 1)
    assert first.shape == (WINDOW,) and first.dtype == np.float32
    second = await asyncio.wait_for(gen.__anext__(), 1)
    assert second.shape == (WINDOW,)
    await gen.aclose()
    assert sw.calls[-1] == ("switch.a", False)


async def test_real_udp_socket() -> None:
    sw = Switches()
    server = MicServer(sw)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    await server.start(port, "127.0.0.1")
    try:
        opening = asyncio.ensure_future(server.open("A", "switch.a", first_packet=2))
        await asyncio.sleep(0.05)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as dev:
            dev.sendto(pcm(160), ("127.0.0.1", port))
        stream = await opening
        assert stream.address == "127.0.0.1"
        assert (await asyncio.wait_for(stream.queue.get(), 1)) == pcm(160)
    finally:
        server.close()
