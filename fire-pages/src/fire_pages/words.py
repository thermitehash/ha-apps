"""A transcript in pieces, each knowing what was heard and how sure it is.

A piece is a word, or a phrase that belongs together. Its ``state`` is "" for
words nobody doubts, "app" when the app corrected it, "help" when it may be
misheard, and "you" once the user fixed or confirmed it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from difflib import SequenceMatcher
import re
from typing import Any

from .calls import SEVERITIES
from .roads import SIDES, is_road_type, sound, split_road, town_name

# Said on every page, so they are no reason for doubt.
SET_WORDS = frozenset(
    {"ems", "call", "called", "for", "from", "first", "page", "fire", "medic"}
    | {"response", "emd", "coded", "uncoded", *(level.lower() for level in SEVERITIES)}
)
_QUOTED = re.compile(
    r"(?<!\w)(?:'(.+?)'|\"(.+?)\""
    r"|\u2018(.+?)\u2019|\u201c(.+?)\u201d)(?!\w)"
)
_TAIL = re.compile(r"[.,;:!?]+$")


@dataclass(frozen=True)
class Piece:
    """One word or phrase."""

    text: str
    heard: str
    state: str = ""


def plain(text: str) -> str:
    """'Oak Hill, Fire.' and 'oak hill fire' compare equal."""
    return " ".join(re.sub(r"[^\w ]", "", text.lower()).split())


def joined(pieces: Iterable[Piece]) -> str:
    """Return the transcript; removed words leave no gap."""
    return " ".join(piece.text for piece in pieces if piece.text)


def pieces_of(text: str) -> list[Piece]:
    """One piece per word."""
    return [Piece(word, word) for word in text.split()]


def load(saved: Iterable[dict[str, Any]]) -> list[Piece]:
    """Read pieces saved with a call."""
    return [Piece(p["text"], p["heard"], p["state"]) for p in saved]


def dress(text: str, like: str) -> str:
    """Give a fix the punctuation that the words it replaces ended with."""
    text = " ".join(text.split())
    tail = _TAIL.search(like)
    return text + tail[0] if text and tail and text[-1].isalnum() else text


def swap(
    pieces: Sequence[Piece], start: int, end: int, text: str | None, state: str
) -> list[Piece]:
    """Make one piece of ``start`` to ``end``, reading ``text`` (None: as now)."""
    old = pieces[start:end]
    now = joined(old)
    heard = " ".join(piece.heard for piece in old if piece.heard)
    new = now if text is None else dress(text, now or heard)
    return [*pieces[:start], Piece(new, heard, state), *pieces[end:]]


def runs(pieces: Sequence[Piece], phrase: str) -> list[tuple[int, int]]:
    """Where untouched pieces read ``phrase``, last first so swaps don't move them."""
    wanted = plain(phrase).split()
    found: list[tuple[int, int]] = []
    start = 0
    while wanted and start <= len(pieces) - len(wanted):
        some = pieces[start : start + len(wanted)]
        if [plain(p.text) for p in some] == wanted and not any(p.state for p in some):
            found.append((start, start + len(wanted)))
            start += len(wanted)
        else:
            start += 1
    return found[::-1]


def quoted(doubts: str) -> list[str]:
    """Return the phrases quoted in the AI's doubts."""
    return ["".join(filter(None, groups)) for groups in _QUOTED.findall(doubts)]


def is_page_time(word: str, paged_at: str) -> bool:
    """Whether four digits are the time of the page, which is said at its end."""
    if not re.fullmatch(r"[0-2]\d[0-5]\d", word):
        return False
    paged = datetime.fromisoformat(paged_at)
    said = int(word[:2]) * 60 + int(word[2:])
    apart = abs(said - paged.hour * 60 - paged.minute)
    return min(apart, 1440 - apart) <= 15


def doubt(
    pieces: Sequence[Piece], phrases: Iterable[str], known: set[str], paged_at: str
) -> list[Piece]:
    """Mark phrases that may be misheard, except those made of known words only."""
    marked = list(pieces)
    for phrase in sorted(set(phrases), key=len, reverse=True):
        words = plain(phrase).split()
        if len(words) > 8 or all(
            word in known or is_page_time(word, paged_at) for word in words
        ):
            continue
        for start, end in runs(marked, phrase):
            marked = swap(marked, start, end, None, "help")
    return marked


def respell(pieces: Sequence[Piece], heard: str, road: str) -> list[Piece]:
    """Write the real road's name wherever the page says one that sounds like it."""
    said = sound(split_road(heard)[0])
    words = road.split()
    if len(words) > 1 and plain(words[0]) in SIDES:
        words = words[1:]
    if len(words) > 1 and is_road_type(plain(words[-1])):
        words = words[:-1]
    name = " ".join(words)
    result = list(pieces)
    for size in (3, 2, 1):
        for start in range(len(result) - size - 1, -1, -1):
            some = result[start : start + size]
            text = plain(joined(some))
            if (
                text
                and all(p.state in ("", "help") for p in some)
                and is_road_type(plain(result[start + size].text).split(" ")[0])
                and text != plain(name)
                and sound(text) == said
            ):
                result = swap(result, start, start + size, name, "app")
    return result


def rewritten(pieces: Sequence[Piece], text: str) -> list[Piece]:
    """Carry the pieces over to a transcript the user typed as a whole."""
    old = [(i, word) for i, p in enumerate(pieces) for word in p.text.split()]
    new = text.split()
    places: dict[int, list[int]] = {}
    matcher = SequenceMatcher(None, [w for _, w in old], new, autojunk=False)
    for a, b, size in matcher.get_matching_blocks():
        for k in range(size):
            places.setdefault(old[a + k][0], []).append(b + k)
    result: list[Piece] = []
    gone: list[str] = []
    done = 0

    def changed(until: int) -> None:
        words = " ".join(new[done:until])
        if words or gone:
            result.append(Piece(words, " ".join(gone), "you"))
        gone.clear()

    for i, piece in enumerate(pieces):
        size = len(piece.text.split())
        at = places.get(i, [])
        if not size:
            result.append(piece)
        elif len(at) == size and at[-1] - at[0] == size - 1:
            changed(at[0])
            result.append(piece)
            done = at[-1] + 1
        elif piece.heard:
            gone.append(piece.heard)
    changed(len(new))
    return result


def alike(phrase: str, names: Iterable[str], least: float) -> list[tuple[float, str]]:
    """Return the names that sound like ``phrase``, and how much."""
    said, length = sound(phrase), len(plain(phrase))
    if length < 3 or not said:
        return []
    scored = (
        (SequenceMatcher(None, said, sound(name)).ratio(), name) for name in names
    )
    return [
        (score, name)
        for score, name in scored
        if score >= least
        and plain(name) != plain(phrase)
        # "Amazon Fire" has the sounds of "EMS" in it, but it's far longer.
        and 0.5 <= len(name) / length <= 2
    ]


def town_words(area: str) -> str:
    """'Mt Example, IL' -> 'Mount Example', as it is said on the radio."""
    return town_name(area.partition(",")[0]).title()
