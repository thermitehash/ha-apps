import math
from pathlib import Path
import shutil
import struct
import sys
import wave

import pytest

from cough_tracker.audio import StreamError, ffmpeg_args, redact, windows
from cough_tracker.classifier import HOP, WINDOW


def test_rtsp_pulls_audio_only() -> None:
    args = ffmpeg_args("rtsps://192.0.2.1:7441/AbCdEf?enableSrtp")
    assert args[args.index("-allowed_media_types") + 1] == "audio"
    assert "-vn" in args and args[-1] == "pipe:1"
    assert args[args.index("-ar") + 1] == "16000"


def test_hls_sends_auth_header() -> None:
    args = ffmpeg_args(
        "http://supervisor/core/api/hls/x/master.m3u8", "Authorization: x\r\n"
    )
    assert args[args.index("-headers") + 1] == "Authorization: x\r\n"
    assert "-allowed_media_types" not in args


def test_redact_hides_tokens_and_passwords() -> None:
    text = "rtsps://192.0.2.1:7441/AbCdEf?enableSrtp failed; rtsp://u:pw@h/s"
    out = redact(text)
    assert "AbCdEf" not in out and "pw" not in out
    assert "192.0.2.1:7441" in out


async def test_windows_overlap_by_half(tmp_path: Path) -> None:
    # A fake "ffmpeg" printing 3 s of a ramp as s16le.
    n = 48_000
    script = tmp_path / "fake.py"
    script.write_text(
        "import sys,struct\n"
        f"sys.stdout.buffer.write(b''.join(struct.pack('<h', i % 30000) for i in range({n})))\n"
    )
    got = []
    with pytest.raises(StreamError, match="ffmpeg exited"):
        async for w in windows([sys.executable, str(script)]):
            got.append(w)
    assert all(len(w) == WINDOW for w in got)
    # 6 chunks of HOP samples -> windows after chunks 2..6.
    assert len(got) == 5
    # Second window starts HOP samples after the first.
    assert got[1][0] == pytest.approx(got[0][HOP], abs=1e-6)


async def test_windows_times_out_on_silence(tmp_path: Path) -> None:
    script = tmp_path / "hang.py"
    script.write_text("import time\ntime.sleep(30)\n")
    with pytest.raises(StreamError, match="No audio"):
        async for _ in windows([sys.executable, str(script)], read_timeout=0.5):
            pass


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
async def test_real_ffmpeg_resamples_a_file(tmp_path: Path) -> None:
    wav = tmp_path / "tone.wav"
    with wave.open(str(wav), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44_100)
        w.writeframes(
            b"".join(
                struct.pack("<hh", v, v)
                for v in (int(8000 * math.sin(i / 20)) for i in range(44_100 * 2))
            )
        )
    args = ffmpeg_args(str(wav))
    got = []
    with pytest.raises(StreamError):
        async for win in windows(args):
            got.append(win)
    # 2 s at 16 kHz -> 32 000 samples -> windows at 0, 8000, 16000.
    assert len(got) == 3
    assert 0.2 < float(abs(got[0]).max()) < 0.3
