from cough_tracker.detector import CoughDetector


def run(scores: list[float], hop: float = 0.5) -> tuple[int, int]:
    det = CoughDetector(0.25)
    coughs = possible = 0
    for i, s in enumerate([*scores, 0.0]):
        c, p = det.feed(i * hop, s)
        coughs += c
        possible += p
    return coughs, possible


def test_one_cough_in_overlapping_windows_counts_once() -> None:
    assert run([0.0, 0.6, 0.8, 0.0]) == (1, 0)


def test_separate_coughs_count_separately() -> None:
    assert run([0.7, 0.0, 0.0, 0.7, 0.0]) == (2, 0)


def test_long_fit_counts_one_per_repeat_interval() -> None:
    # 3 s above threshold: counted at 0, 1.5 and 3.0 s.
    assert run([0.9] * 7) == (3, 0)


def test_near_miss_is_possible_not_counted() -> None:
    assert run([0.0, 0.18, 0.22, 0.0, 0.1]) == (0, 1)


def test_reset_starts_a_new_run() -> None:
    det = CoughDetector(0.25)
    assert det.feed(0, 0.9) == (True, False)
    det.reset()
    assert det.feed(0.5, 0.9) == (True, False)
