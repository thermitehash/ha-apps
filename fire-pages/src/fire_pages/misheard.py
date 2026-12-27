"""What the machine often mishears, learned from the user's corrections.

Kept in one file under /data. A fix is only repeated by itself beside the same
word as before, so correcting one page can't rewrite unrelated ones.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass, field
import json
import logging
from pathlib import Path
from typing import Any

from .roads import short_type
from .words import Piece, joined, pieces_of, plain, runs, swap

_LOGGER = logging.getLogger(__name__)
LONGEST = 6
# Too common to say anything about the words next to them.
COMMON = frozenset(
    """
    a an and are as at be been by for from going had has have he her his i in is it
    its my of on or our out she so that the their there they this to up was we
    were will with yeah you
    """.split()  # noqa: SIM905
)
# A wrong guess here changes what the call is, so these are only suggested.
WEIGHTY = frozenset(
    """
    omega alpha bravo charlie delta echo male female man woman boy girl conscious
    unconscious breathing not no first alarm still supervisory
    """.split()  # noqa: SIM905
)


@dataclass
class Entry:
    """One thing heard, and what it turned out to be."""

    heard: str
    meant: str
    # Call key -> the words before and after it there.
    calls: dict[str, list[str]] = field(default_factory=dict)
    # Calls where the user said that this was heard right.
    kept: list[str] = field(default_factory=list)
    # Removed by the user; only a fix in another call brings it back.
    off: bool = False

    @property
    def vague(self) -> bool:
        """Whether it's an everyday word, which is mostly heard right."""
        return self.heard in COMMON or len(self.heard) <= 2

    def near(self, before: str, after: str) -> int:
        """How many of the two words around it are the same as in a fixed call."""
        return max(
            sum(
                bool(now) and now == then and now not in COMMON
                for now, then in zip((before, after), around, strict=True)
            )
            for around in self.calls.values()
        )

    def fits(self, before: str, after: str) -> bool:
        """Whether to correct it between these two words without asking."""
        words = {*self.heard.split(), *plain(self.meant).split()}
        if words & WEIGHTY:
            return False
        near = self.near(before, after)
        return near == 2 if self.kept or self.vague else near >= 1


def changes(pieces: Sequence[Piece]) -> Iterable[tuple[str, str, list[str]]]:
    """Return what the user fixed: heard, meant, and the words around it."""
    for i, piece in enumerate(pieces):
        if piece.state != "you" or not piece.text or not piece.heard:
            continue
        around = [
            _edge(pieces[:i][::-1], last=True),
            _edge(pieces[i + 1 :], last=False),
        ]
        found = compared(piece.heard, piece.text, around)
        if found:
            yield found


def _edge(pieces: Sequence[Piece], *, last: bool) -> str:
    """Return the nearest word on one side."""
    for piece in pieces:
        words = plain(piece.text).split()
        if words:
            return short_type(words[-1 if last else 0])
    return ""


def compared(
    heard: str, meant: str, around: Sequence[str]
) -> tuple[str, str, list[str]] | None:
    """Cut a fix down to the words that differ. None when there's nothing to learn."""
    before, after = around
    old = plain(heard).split()
    new = [word for word in meant.split() if plain(word)]
    while old and new and old[0] == plain(new[0]):
        before = old.pop(0)
        new.pop(0)
    while old and new and old[-1] == plain(new[-1]):
        after = old.pop()
        new.pop()
    text = " ".join(new).strip(" .,;:!?")
    if not old or not text or len(old) > LONGEST or len(new) > LONGEST:
        return None
    # Grammar, such as "a" for "an".
    if COMMON.issuperset([*old, *plain(text).split()]):
        return None
    # A number belongs to one call, never to the next.
    if any(c.isdigit() for c in text) or all(word.isdigit() for word in old):
        return None
    return " ".join(old), text, [before, after]


class Misheard:
    """The learned list."""

    def __init__(self, path: Path) -> None:
        """Load ``path``, or start empty."""
        self._path = path
        self.new = not path.is_file()
        self.entries: list[Entry] = []
        if not self.new:
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.entries = [Entry(**entry) for entry in saved]
            except (OSError, ValueError, TypeError) as err:
                _LOGGER.error("The list of misheard words can't be read: %s", err)

    def _save(self) -> None:
        temp = self._path.with_suffix(".tmp")
        temp.write_text(
            json.dumps([asdict(entry) for entry in self.entries]), encoding="utf-8"
        )
        temp.replace(self._path)
        self.new = False

    def _entry(self, heard: str, meant: str) -> Entry | None:
        for entry in self.entries:
            if entry.heard == heard and plain(entry.meant) == plain(meant):
                return entry
        return None

    def learn(
        self,
        key: str,
        pieces: Sequence[Piece],
        extra: Iterable[tuple[str, str, list[str]]] = (),
    ) -> None:
        """Replace what this call taught with what its pieces show now."""
        for entry in self.entries:
            if key in entry.kept:
                entry.kept.remove(key)
            if not entry.off:
                entry.calls.pop(key, None)
        for heard, meant, around in [*extra, *changes(pieces)]:
            known = self._entry(heard, meant)
            entry = known or Entry(heard, meant)
            if known is None:
                self.entries.append(entry)
            if key not in entry.calls:
                entry.off = False
            entry.calls[key] = list(around)
        self.entries = [entry for entry in self.entries if entry.calls]
        right = {
            plain(p.heard)
            for p in pieces
            if p.state == "you" and plain(p.text) == plain(p.heard)
        }
        for entry in self.entries:
            if entry.heard in right:
                entry.kept.append(key)
        self._save()

    def remove(self, heard: str, meant: str) -> None:
        """Stop using one entry."""
        entry = self._entry(heard, meant)
        if entry:
            entry.off = True
            self._save()

    def active(self) -> list[Entry]:
        """Entries in use, the most seen first."""
        return sorted(
            (entry for entry in self.entries if not entry.off),
            key=lambda entry: (-len(entry.calls), entry.heard),
        )

    def meanings(self, phrase: str) -> list[str]:
        """Return what a phrase, or a part of it, turned out to be before."""
        found = []
        for entry in self.active():
            pieces = pieces_of(phrase)
            for start, end in runs(pieces, entry.heard):
                pieces = swap(pieces, start, end, entry.meant, "app")
            if any(piece.state for piece in pieces):
                found.append(joined(pieces).rstrip(".,;:!?"))
        return found

    def apply(self, pieces: Sequence[Piece], *, fix: bool) -> list[Piece]:
        """Correct what is known, and mark what only may be.

        Without ``fix`` everything is only marked, for a call already saved.
        """
        result = list(pieces)
        phrases = {entry.heard for entry in self.active()}
        for phrase in sorted(phrases, key=len, reverse=True):
            entries = [e for e in self.active() if e.heard == phrase]
            for start, end in runs(result, phrase):
                before = _edge(result[:start][::-1], last=True)
                after = _edge(result[end:], last=False)
                sure = [e for e in entries if fix and e.fits(before, after)]
                if len(sure) == 1:
                    result = swap(result, start, end, sure[0].meant, "app")
                elif any(
                    not e.kept and (not e.vague or e.near(before, after))
                    for e in entries
                ):
                    result = swap(result, start, end, None, "help")
        return result

    def view(self) -> list[dict[str, Any]]:
        """Return the list for the page."""
        return [
            {"heard": e.heard, "meant": e.meant, "calls": len(e.calls)}
            for e in self.active()
        ]
