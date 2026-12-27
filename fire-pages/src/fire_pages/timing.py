"""Where in a recording each word of its transcript was said, roughly.

Home Assistant's speech-to-text gives no times. Pages are full of silence and
tones, though, so the text is laid out over the speech alone, with its pauses
between sentences where they fit best.
"""

from __future__ import annotations

from array import array
from collections.abc import Sequence
from itertools import accumulate, groupby, pairwise
from math import inf, log10, sqrt
import re
import sys

RATE = 16000
STEP = 0.05  # seconds per frame
# Speech is this much quieter than its loud parts at most, in dB.
DEPTH = 24
# A pager tone holds its loudness and pitch this long; a voice doesn't.
TONE_FRAMES = 10
# FireTextResponse starts a recording with one second of an alert sound. It
# wavers like a voice, but no voice is this loud for that long, in dB.
ALERT_FRAMES = 20
ALERT_LEVEL = -7
# Shorter gaps are inside a word, shorter sounds are a radio's click.
SHORTEST_GAP = 0.2
SHORTEST_SPEECH = 0.4

# What a pause in the middle of a sentence counts against a split.
INSIDE_A_SENTENCE = 0.5

type Span = tuple[float, float]


def speech(wav: bytes) -> list[Span]:
    """Return start and end, in seconds, of every stretch of speech."""
    samples = array("h", wav[44 : len(wav) - len(wav) % 2])
    if sys.byteorder == "big":
        samples.byteswap()
    size = int(RATE * STEP)
    levels, pitches = [], []
    for at in range(0, len(samples) - size + 1, size):
        frame = samples[at : at + size]
        power = sum(s * s for s in frame) / size
        levels.append(20 * log10(sqrt(power) / 32768 + 1e-6))
        signs = [s > 0 for s in frame]
        pitches.append(sum(a != b for a, b in pairwise(signs)))
    voiced = [True] * len(levels)
    opening = [10 ** (level / 10) for level in levels[:ALERT_FRAMES]]
    if opening and 10 * log10(sum(opening) / ALERT_FRAMES) > ALERT_LEVEL:
        voiced[:ALERT_FRAMES] = [False] * len(opening)
    for at in range(len(levels) - TONE_FRAMES + 1):
        window = slice(at, at + TONE_FRAMES)
        if (
            max(levels[window]) - min(levels[window]) < 1.5
            and max(pitches[window]) - min(pitches[window]) <= 4
        ):
            voiced[window] = [False] * TONE_FRAMES
    loud = sorted(v for v, on in zip(levels, voiced, strict=True) if on and v > -60)
    if not loud:
        return []
    floor = loud[len(loud) * 9 // 10] - DEPTH
    spans: list[Span] = []
    at = 0
    for on, group in groupby(
        on and level > floor for on, level in zip(voiced, levels, strict=True)
    ):
        length = len(list(group))
        start, end = at * STEP, (at + length) * STEP
        at += length
        if not on:
            continue
        if spans and start - spans[-1][1] < SHORTEST_GAP:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return [span for span in spans if span[1] - span[0] >= SHORTEST_SPEECH]


def effort(word: str) -> float:
    """Return about how long a word takes to say, in letters."""
    digits = sum(c.isdigit() for c in word)
    letters = sum(c.isalpha() for c in word)
    if word.isupper() and letters > 1:
        letters *= 3
    return 1 + letters + 4 * digits


def starts(words: Sequence[str], spans: Sequence[Span]) -> list[float]:
    """Return about when each word starts, in seconds.

    The words are split over the stretches of speech so that each stretch gets
    about what fits in it, and splits prefer the end of a sentence.
    """
    if not words or not spans:
        return []
    said = [0.0, *accumulate(map(effort, words))]
    pace = sum(end - start for start, end in spans) / said[-1]
    # best[i]: the least misfit with the first i words used up so far.
    best = [0.0] + [inf] * len(words)
    splits = []
    for start, end in spans:
        room = end - start
        now, came = [inf] * len(best), [0] * len(best)
        for i in range(len(best)):
            for j in range(i + 1):
                if best[j] == inf:
                    continue
                misfit = (room - (said[i] - said[j]) * pace) ** 2 / (room + 0.5)
                if 0 < i < len(words) and not re.search(r"[.?!,]$", words[i - 1]):
                    misfit += INSIDE_A_SENTENCE
                if best[j] + misfit < now[i]:
                    now[i], came[i] = best[j] + misfit, j
        best = now
        splits.append(came)
    found = [0.0] * len(words)
    last = len(words)
    for (start, end), came in zip(reversed(spans), reversed(splits), strict=True):
        first = came[last]
        total = said[last] - said[first]
        for i in range(first, last):
            found[i] = round(start + (end - start) * (said[i] - said[first]) / total, 2)
        last = first
    return found
