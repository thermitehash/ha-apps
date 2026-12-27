"""Notification rules: the first rule that fits a call decides how it alerts."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
import logging
from pathlib import Path
from typing import Any

from .calls import ALARM_TYPES, FIRST_ALARM, KINDS, alarm_type_from_words
from .store import Call

_LOGGER = logging.getLogger(__name__)
LEVELS = ("critical", "time-sensitive", "active", "passive", "none")
RISKS = ("high", "watch", "unknown", "none")
MAX_RULES = 30


@dataclass(frozen=True)
class Rule:
    """Empty lists and texts mean "any"."""

    name: str
    level: str
    kinds: tuple[str, ...] = ()
    risks: tuple[str, ...] = ()
    within_miles: float | None = None
    words: str = ""
    alarm_types: tuple[str, ...] = ()
    not_mutual_aid: bool = False

    def fits(self, call: Call) -> bool:
        """Whether every condition holds for this call."""
        if self.kinds and call.kind not in self.kinds:
            return False
        if self.risks and call.risk not in self.risks:
            return False
        if self.within_miles is not None and (
            call.miles is None or call.miles > self.within_miles
        ):
            return False
        # A page taken for a medical call has no type, but may still name one.
        alarm_type = call.alarm_type or alarm_type_from_words(call.transcript)
        if self.alarm_types and alarm_type not in self.alarm_types:
            return False
        if self.not_mutual_aid and call.mutual_aid:
            return False
        text = f"{call.units} {call.nature} {call.details} {call.transcript}".lower()
        return self.words.lower() in text


FIRST_ALARM_RULE = Rule(
    "First Alarm, not mutual aid",
    "critical",
    alarm_types=(FIRST_ALARM,),
    not_mutual_aid=True,
)
DEFAULTS = (
    FIRST_ALARM_RULE,
    Rule("Risk to my home", "critical", risks=("high",)),
    Rule(
        "Fire or hazard that may be near",
        "time-sensitive",
        kinds=(
            *("structure_fire", "grass_fire", "vehicle_fire"),
            *("hazmat_gas", "lines_down"),
        ),
        risks=("watch", "unknown"),
    ),
    Rule("Every other call", "active"),
)


def parse_rules(data: Any) -> tuple[Rule, ...]:
    """Check rules from the page or disk; raise ValueError with the reason."""
    if not isinstance(data, list) or len(data) > MAX_RULES:
        raise ValueError(f"Use up to {MAX_RULES} rules.")
    return tuple(_parse(item) for item in data)


def _parse(item: Any) -> Rule:
    if not isinstance(item, dict):
        raise ValueError("Bad rule")
    name, words = item.get("name"), item.get("words", "")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Every rule needs a name.")
    if not isinstance(words, str) or len(name) > 80 or len(words) > 80:
        raise ValueError(f"{name[:80]}: that text is too long.")
    if item.get("level") not in LEVELS:
        raise ValueError(f"{name}: choose how it alerts.")
    kinds, risks = item.get("kinds") or [], item.get("risks") or []
    if not (_within(kinds, KINDS) and _within(risks, RISKS)):
        raise ValueError(f"{name}: unknown choice.")
    alarm_types = item.get("alarm_types") or []
    not_mutual_aid = item.get("not_mutual_aid", False)
    if not _within(alarm_types, ALARM_TYPES) or not isinstance(not_mutual_aid, bool):
        raise ValueError(f"{name}: unknown choice.")
    distance = item.get("within_miles")
    if distance is not None and (
        isinstance(distance, bool)
        or not isinstance(distance, int | float)
        or not 0 < distance <= 500
    ):
        raise ValueError(f"{name}: distance must be between 0 and 500 miles.")
    return Rule(
        name.strip(),
        item["level"],
        tuple(kinds),
        tuple(risks),
        distance,
        words.strip(),
        tuple(alarm_types),
        not_mutual_aid,
    )


def _within(values: Any, known: Any) -> bool:
    return isinstance(values, list) and all(
        isinstance(v, str) and v in known for v in values
    )


class RuleBook:
    """The saved rules."""

    def __init__(self, path: Path) -> None:
        """Load ``path``, or start with the defaults."""
        self._path = path
        self.rules: tuple[Rule, ...] = DEFAULTS
        if path.is_file():
            try:
                saved = json.loads(path.read_text(encoding="utf-8"))
                self.rules = parse_rules(saved)
                # Rules saved before 0.8.0 couldn't check the type.
                if saved and not any("alarm_types" in rule for rule in saved):
                    self.rules = (FIRST_ALARM_RULE, *self.rules)
            except ValueError as err:
                _LOGGER.error("Saved rules can't be read, using the defaults: %s", err)

    def as_json(self) -> list[dict[str, Any]]:
        """Return the rules as plain data."""
        return [asdict(rule) for rule in self.rules]

    def save(self, rules: tuple[Rule, ...]) -> None:
        """Replace the rules."""
        self.rules = rules
        temp = self._path.with_suffix(".tmp")
        temp.write_text(json.dumps(self.as_json()), encoding="utf-8")
        temp.replace(self._path)

    def match(self, call: Call) -> Rule | None:
        """Return the first rule that fits."""
        return next((rule for rule in self.rules if rule.fits(call)), None)
