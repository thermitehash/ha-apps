"""The two command-line tools: ffmpeg (audio) and tesseract (screenshots)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from .sources import SourceError


async def _run(args: list[str], data: bytes, limit: float, failed: str) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except FileNotFoundError as err:
        raise SourceError(f"{args[0]} is not installed.") from err
    try:
        async with asyncio.timeout(limit):
            out, _ = await proc.communicate(data)
    except TimeoutError as err:
        proc.kill()
        await proc.wait()
        raise SourceError(failed) from err
    if proc.returncode != 0 or not out:
        raise SourceError(failed)
    return out


async def to_wav(audio: bytes) -> bytes:
    """Convert a recording to the 16 kHz mono WAV speech-to-text expects."""
    pcm = await _run(
        [
            *("ffmpeg", "-v", "error", "-i", "pipe:0", "-t", "300"),
            *("-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"),
        ],
        audio,
        60,
        "That recording couldn't be decoded.",
    )
    size = len(pcm)
    header = (
        b"RIFF"
        + (36 + size).to_bytes(4, "little")
        + b"WAVEfmt "
        + (16).to_bytes(4, "little")
        + (1).to_bytes(2, "little")
        + (1).to_bytes(2, "little")
        + (16000).to_bytes(4, "little")
        + (32000).to_bytes(4, "little")
        + (2).to_bytes(2, "little")
        + (16).to_bytes(2, "little")
        + b"data"
        + size.to_bytes(4, "little")
    )
    return header + pcm


UNREADABLE = "That picture couldn't be read. Paste the link instead."
# Notifications are white text over a photo in both light and dark mode, so the
# first look keeps only near-white pixels. The second suits dark text on light.
LOOKS = ("format=gray,lutyuv=y='if(gt(val,215),0,255)'", "format=gray")


async def read_screenshot(image: bytes) -> AsyncIterator[str]:
    """Read the text in a screenshot, on this machine, one reading per look."""
    for look in LOOKS:
        picture = await _run(
            [
                *("ffmpeg", "-v", "error", "-i", "pipe:0", "-vf", look),
                *("-frames:v", "1", "-f", "image2pipe", "-c:v", "png", "pipe:1"),
            ],
            image,
            30,
            UNREADABLE,
        )
        text = await _run(
            ["tesseract", "stdin", "stdout", "--psm", "11", "-l", "eng"],
            picture,
            60,
            UNREADABLE,
        )
        yield text.decode("utf-8", "replace")
