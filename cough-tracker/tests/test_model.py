"""Real YAMNet, when the model file is available (CI downloads it)."""

import os
from pathlib import Path
import time

import numpy as np
import pytest

from cough_tracker.classifier import WINDOW

MODEL = Path(os.environ.get("COUGH_TRACKER_MODEL", "/opt/models/yamnet.tflite"))
pytestmark = pytest.mark.skipif(
    not MODEL.is_file(), reason="YAMNet model not downloaded"
)


def test_quiet_and_steady_noise_are_not_coughs() -> None:
    from cough_tracker.classifier import YamnetScorer

    scorer = YamnetScorer(MODEL)
    rng = np.random.default_rng(0)
    silence = np.zeros(WINDOW, dtype=np.float32)
    # Brown noise, like a sound machine.
    brown = np.cumsum(rng.normal(0, 1, WINDOW)).astype(np.float32)
    brown = (brown - brown.mean()) / np.abs(brown).max() * 0.1
    assert scorer.score(silence) < 0.05
    assert scorer.score(brown.astype(np.float32)) < 0.1


def test_inference_is_cheap() -> None:
    from cough_tracker.classifier import YamnetScorer

    scorer = YamnetScorer(MODEL)
    window = np.zeros(WINDOW, dtype=np.float32)
    scorer.score(window)
    start = time.perf_counter()
    for _ in range(20):
        scorer.score(window)
    # Two windows a second per room; leave lots of headroom.
    assert (time.perf_counter() - start) / 20 < 0.25
