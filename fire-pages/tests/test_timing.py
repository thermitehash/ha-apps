"""Finding when each word was said."""

import math
import random
import struct

from fire_pages.store import Call
from fire_pages.timing import RATE, speech, starts

from .conftest import STAMP, Rig


def wav(*parts: tuple[str, float]) -> bytes:
    """Make a recording of silence, tones and something as uneven as a voice."""
    dice = random.Random(1)
    samples: list[int] = []
    for kind, seconds in parts:
        for at in range(round(seconds * RATE)):
            if kind == "tone":
                samples.append(int(20000 * math.sin(at * 0.4)))
            elif kind == "voice":
                swell = 1.2 + math.sin(at / 900)
                samples.append(int(3000 * swell * dice.uniform(-1, 1)))
            else:
                samples.append(dice.randint(-3, 3))
    return bytes(44) + struct.pack(f"<{len(samples)}h", *samples)


PAGE = wav(
    ("tone", 1),
    ("voice", 2),
    ("silence", 0.5),
    ("tone", 1),
    ("silence", 1),
    ("voice", 1),
    ("silence", 0.5),
    ("voice", 3),
    ("silence", 15),
)
SAID = "Engine 1 to a grass fire. 12 Test Rd. The caller sees smoke and flames near a barn."


def test_speech() -> None:
    """Tones, clicks and the silence at the end aren't speech."""
    found = speech(PAGE)
    for (start, end), (begin, stop) in zip(
        found, [(1, 3), (5.5, 6.5), (7, 10)], strict=True
    ):
        assert abs(start - begin) <= 0.1
        assert abs(end - stop) <= 0.1
    assert speech(wav(("tone", 1), ("silence", 1))) == []
    assert speech(wav(("silence", 1), ("voice", 0.2), ("silence", 1))) == []
    assert speech(bytes(44)) == []


def test_starts() -> None:
    """Sentences land on the stretches of speech they fit."""
    words = SAID.split()
    found = starts(words, speech(PAGE))
    assert found == sorted(found)
    for word, at in (("Engine", 1), ("12", 5.5), ("The", 7)):
        assert abs(found[words.index(word)] - at) <= 0.15
    assert starts([], [(0, 1)]) == starts(["Fire"], []) == []


async def test_times(rig: Rig) -> None:
    """The page gets one time per word, also after a fix."""
    store = rig.pipeline.store
    call = Call(STAMP, "2026-01-02T15:30:45", "test", status="done", transcript=SAID)
    store.save(call)

    async def times() -> list[float]:
        answer = await rig.client.get(f"/api/calls/{STAMP}/times")
        found = await answer.json()
        assert isinstance(found, list)
        return found

    assert await times() == []  # no recording
    rig.pipeline._speech = STAMP, speech(PAGE)
    store.save_audio(STAMP, b"kept")
    before = await times()
    assert len(before) == len(SAID.split())
    body = {"start": 6, "end": 8, "was": "12 Test", "text": "14 Test"}
    status, answer = await rig.post(f"/api/calls/{STAMP}/words", json=body)
    assert status == 200
    after = await times()
    assert len(after) == len(answer["words"])
    assert after[6] == before[6]
    assert (await rig.client.get("/api/calls/none/times")).status == 404
