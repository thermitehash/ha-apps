"""ffmpeg pulls only the camera's audio, as 16 kHz mono PCM on stdout."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
import contextlib
import logging
import re

import numpy as np
import numpy.typing as npt

from .classifier import HOP, SAMPLE_RATE, WINDOW, pcm_to_float

_LOGGER = logging.getLogger(__name__)
#: No audio for this long means the stream is stuck.
READ_TIMEOUT_S = 30.0
_CREDENTIALS_RE = re.compile(r"(://)[^/@\s]+@")
_PATH_TOKEN_RE = re.compile(r"(rtsps?://[^/\s]+/)[^\s?]+")


class StreamError(Exception):
    """The audio stream couldn't be opened or stopped delivering."""


def redact(text: str) -> str:
    """Hide credentials and stream tokens (UniFi puts them in the path)."""
    text = _CREDENTIALS_RE.sub(r"\1***@", text)
    return _PATH_TOKEN_RE.sub(r"\1***", text)


def ffmpeg_args(url: str, headers: str | None = None) -> list[str]:
    """Command line for an audio-only pull.

    RTSP asks the camera for the audio track only (``allowed_media_types``),
    so no video crosses the network. HLS through Core has to download the
    video segments too, but ``-vn`` skips decoding them.
    """
    args = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
    if url.startswith(("rtsp://", "rtsps://")):
        args += [
            "-rtsp_transport",
            "tcp",
            "-allowed_media_types",
            "audio",
            "-timeout",
            "15000000",
        ]
    else:
        args += ["-rw_timeout", "15000000"]
        if headers:
            args += ["-headers", headers]
    args += [
        "-i",
        url,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    return args


async def windows(
    args: Sequence[str], read_timeout: float = READ_TIMEOUT_S
) -> AsyncIterator[npt.NDArray[np.float32]]:
    """Run ffmpeg and yield ``WINDOW``-sample windows every ``HOP`` samples.

    Raises :class:`StreamError` when ffmpeg exits or goes quiet. The process
    is killed when the iterator is closed.
    """
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    assert proc.stdout is not None
    buf = np.zeros(0, dtype=np.float32)
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(
                    proc.stdout.readexactly(HOP * 2), read_timeout
                )
            except TimeoutError as err:
                raise StreamError(f"No audio for {read_timeout:.0f} s") from err
            except asyncio.IncompleteReadError as err:
                stderr = b""
                if proc.stderr is not None:
                    with contextlib.suppress(TimeoutError):
                        stderr = await asyncio.wait_for(proc.stderr.read(2000), 2)
                await proc.wait()
                message = redact(stderr.decode(errors="replace").strip())
                raise StreamError(
                    f"ffmpeg exited ({proc.returncode})"
                    + (f": {message.splitlines()[-1]}" if message else "")
                ) from err
            buf = np.concatenate([buf, pcm_to_float(chunk)])
            if len(buf) >= WINDOW:
                yield buf[-WINDOW:].copy()
                buf = buf[-(WINDOW - HOP) :]
    finally:
        if proc.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), 5)
