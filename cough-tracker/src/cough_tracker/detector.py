"""Turn per-window cough scores into counted coughs.

The classifier scores ~1 s windows every 0.5 s, so one cough shows up in two
(sometimes three) overlapping windows. A cough is counted when the score
rises to the threshold; while it stays there, another is counted every
``repeat_s`` (a run of back-to-back coughs keeps the score high). Close
coughs in a fit are therefore under-counted rather than over-counted.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Below this, a window doesn't count, but a peak above it is reported as a
#: "possible" cough so the threshold can be tuned from real nights.
POSSIBLE_FLOOR = 0.15


@dataclass(slots=True)
class CoughDetector:
    """Rising-edge cough counter with a repeat interval."""

    threshold: float
    repeat_s: float = 1.5
    _above: bool = field(default=False, init=False)
    _last_count_t: float = field(default=float("-inf"), init=False)
    _possible_peak: float = field(default=0.0, init=False)

    def feed(self, t: float, score: float) -> tuple[bool, bool]:
        """Feed one window's score at time ``t``.

        Returns ``(cough, possible)``: ``cough`` when a cough is counted now,
        ``possible`` when a sub-threshold peak (a near miss) just ended.
        """
        cough = False
        possible = False
        if score >= self.threshold:
            if not self._above or t - self._last_count_t >= self.repeat_s:
                cough = True
                self._last_count_t = t
            self._above = True
            self._possible_peak = 0.0
            return cough, possible
        self._above = False
        if score >= POSSIBLE_FLOOR:
            self._possible_peak = max(self._possible_peak, score)
        elif self._possible_peak:
            possible = True
            self._possible_peak = 0.0
        return cough, possible

    def reset(self) -> None:
        """Forget the current run (stream restarted or gate closed)."""
        self._above = False
        self._possible_peak = 0.0
