"""YAMNet (AudioSet, 521 classes) on LiteRT: one cough score per window."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Protocol

import numpy as np
import numpy.typing as npt

SAMPLE_RATE = 16_000
#: YAMNet's input: 0.975 s of 16 kHz mono float32 in [-1, 1].
WINDOW = 15_600
#: Score a new window every 0.5 s (half-overlapping).
HOP = 8_000
#: AudioSet class indices (yamnet_class_map.csv).
COUGH = 42
DEFAULT_MODEL = Path("/opt/models/yamnet.tflite")


class Scorer(Protocol):
    """Anything that scores one window."""

    def score(self, window: npt.NDArray[np.float32]) -> float:
        """Cough probability for one ``WINDOW``-sample window."""
        ...


class YamnetScorer:
    """Runs the TFLite model on one CPU thread (light on the N2)."""

    def __init__(self, model: Path = DEFAULT_MODEL, threads: int = 1) -> None:
        """Load the model."""
        from ai_edge_litert.interpreter import Interpreter  # noqa: PLC0415

        self._interp = Interpreter(model_path=str(model), num_threads=threads)
        self._interp.allocate_tensors()
        self._input = self._interp.get_input_details()[0]["index"]
        self._output = self._interp.get_output_details()[0]["index"]
        # One interpreter for every room; it is not safe to call concurrently.
        self._lock = threading.Lock()

    def score(self, window: npt.NDArray[np.float32]) -> float:
        """Cough probability for one window."""
        with self._lock:
            self._interp.set_tensor(self._input, window.astype(np.float32, copy=False))
            self._interp.invoke()
            return float(self._interp.get_tensor(self._output)[0][COUGH])


def pcm_to_float(pcm: bytes) -> npt.NDArray[np.float32]:
    """Signed 16-bit little-endian mono PCM to float32 in [-1, 1]."""
    return (np.frombuffer(pcm, dtype="<i2").astype(np.float32)) / 32768.0
