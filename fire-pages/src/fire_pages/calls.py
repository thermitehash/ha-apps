"""Kinds of call, distance and risk to home. No I/O here."""

from __future__ import annotations

from math import asin, cos, radians, sin, sqrt
import re

from .roads import ROAD_TYPES

GROUPS = ("Medical", "Fire", "Alarm", "Crash or rescue", "Hazard", "Other")
# kind -> (label, group)
KINDS: dict[str, tuple[str, str]] = {
    "medical": ("Medical", "Medical"),
    "lift_assist": ("Lift assist", "Medical"),
    "structure_fire": ("Structure fire", "Fire"),
    "grass_fire": ("Grass or field fire", "Fire"),
    "vehicle_fire": ("Vehicle fire", "Fire"),
    "fire_alarm": ("Fire alarm", "Alarm"),
    "crash": ("Vehicle crash", "Crash or rescue"),
    "rescue": ("Rescue", "Crash or rescue"),
    "hazmat_gas": ("Gas or hazmat", "Hazard"),
    "lines_down": ("Lines down", "Hazard"),
    "other": ("Other", "Other"),
    "unknown": ("Unknown", "Other"),
}
# Miles from home: (high within, watch within). A rough guide, not a forecast:
# it knows nothing about wind, terrain or how large the incident is.
REACH: dict[str, tuple[float, float]] = {
    "structure_fire": (0.25, 1.0),
    "grass_fire": (1.0, 3.0),
    "vehicle_fire": (0.1, 0.5),
    "hazmat_gas": (1.0, 3.0),
    "lines_down": (0.1, 0.25),
}
# Used only when no AI task answered. First match wins.
_WORDS = (
    ("hazmat_gas", r"gas (?:leak|odor|smell)|odor of gas|hazmat|propane|chemical"),
    ("lines_down", r"(?:line|wire)s? (?:is |are )?down|arcing"),
    ("vehicle_fire", r"(?:vehicle|car|truck|semi) (?:is )?(?:on )?fire"),
    ("grass_fire", r"(?:grass|field|brush|corn|bean|ditch) fire"),
    ("fire_alarm", r"(?:fire|smoke) (?:alarm|detector)|alarm activation"),
    ("structure_fire", r"(?:structure|house|building|garage|barn|kitchen) fire"),
    ("crash", r"accident|crash|collision|rollover|\bmvc\b|\bmva\b"),
    ("lift_assist", r"lift assist"),
    ("rescue", r"rescue call|entrap|water rescue"),
    ("medical", r"\bems\b|medical|year[- ]old|chest pain|breathing|unresponsive"),
)


def kind_from_words(transcript: str) -> str:
    """Guess the kind of call from plain words."""
    text = transcript.lower()
    for kind, pattern in _WORDS:
        if re.search(pattern, text):
            return kind
    return "unknown"


_MUTUAL_AID = re.compile(
    r"\bmutual[\s-]+aid\b"
    r"(?!(?:\s+(?:is|was|requested|coming|responding|en|route|companies|units))*"
    r"\s+from\b)",
    re.I,
)


def says_mutual_aid(transcript: str) -> bool:
    """Whether the page itself speaks of giving mutual aid, not of getting it."""
    return _MUTUAL_AID.search(transcript) is not None


def is_medical(kind: str) -> bool:
    """Whether a kind of call has a severity."""
    return KINDS.get(kind, KINDS["unknown"])[1] == "Medical"


# MPDS chief complaint cards: number and name only. 35 (UK) and 37 (callers who
# are medically trained) are left out.
CARDS = {
    1: "Abdominal Pain/Problems",
    2: "Allergies/Envenomations",
    3: "Animal Bites/Attacks",
    4: "Assault/Sexual Assault",
    5: "Back Pain (Non-Traumatic)",
    6: "Breathing Problems",
    7: "Burns/Explosion",
    8: "Carbon Monoxide/Inhalation/HAZMAT",
    9: "Cardiac or Respiratory Arrest/Death",
    10: "Chest Pain",
    11: "Choking",
    12: "Convulsions/Seizures",
    13: "Diabetic Problems",
    14: "Drowning/Diving Accident",
    15: "Electrocution/Lightning",
    16: "Eye Problems/Injuries",
    17: "Falls",
    18: "Headache",
    19: "Heart Problems/A.I.C.D.",
    20: "Heat/Cold Exposure",
    21: "Hemorrhage/Lacerations",
    22: "Inaccessible Incident/Entrapments",
    23: "Overdose/Poisoning",
    24: "Pregnancy/Childbirth/Miscarriage",
    25: "Psychiatric/Suicide Attempt",
    26: "Sick Person",
    27: "Stab/Gunshot/Penetrating Trauma",
    28: "Stroke (CVA)/TIA",
    29: "Traffic/Transportation Incidents",
    30: "Traumatic Injuries",
    31: "Unconscious/Fainting",
    32: "Unknown Problem",
    33: "Interfacility Transfer/Palliative Care",
    34: "Automatic Crash Notification",
    36: "Pandemic/Epidemic/Outbreak",
}

# The dispatcher's level for a medical call (MPDS), lowest first.
SEVERITIES = ("Omega", "Alpha", "Bravo", "Charlie", "Delta", "Echo")
_LEVEL = rf"({'|'.join(SEVERITIES)}|Alfa)"
_AFTER = r"[\s-]+(?:level\s+)?(?:response|call|level|priority|determinant)\b"
_SEVERITY = re.compile(
    rf"\b{_LEVEL}{_AFTER}|\b(?:level|priority|determinant)\s+{_LEVEL}\b", re.I
)


# Said to have no level at all, which is not the same as a level not heard.
NO_EMD = "No EMD"
_NO_EMD = re.compile(
    r"\b(?:no|not|non|without)[\s-]+(?:an?\s+)?(?:E\.?\s?M\.?\s?D\b|determinant\b)"
    r"|\bun-?coded\b|\bnot\s+coded\b",
    re.I,
)


def severity_from_words(transcript: str) -> str:
    """Return the level the dispatcher said, or "" when none or two were heard.

    NO_EMD when the page says there is none.
    """
    said = {(m[1] or m[2]).capitalize() for m in _SEVERITY.finditer(transcript)}
    levels = {"Alpha" if level == "Alfa" else level for level in said}
    if not levels and _NO_EMD.search(transcript):
        return NO_EMD
    return levels.pop() if len(levels) == 1 else ""


# What a call that isn't medical is paged as; "" when it is none of these.
FIRST_ALARM = "First Alarm"
ALARM_TYPES = ("Still", "Supervisory", FIRST_ALARM)
# "Still" is also an everyday word, so it counts only where it names the call.
_ALARM_TYPES = {
    "Still": re.compile(
        r"\bstill[\s-]+(?:alarm|response|assignment)\b"
        r"|\ba[\s-]+still(?=\s+(?:at|for|to|on)\b|\s*[.,;]|\s*$)",
        re.I,
    ),
    "Supervisory": re.compile(r"\bsupervisory\b", re.I),
    FIRST_ALARM: re.compile(r"\b(?:first|1st)[\s-]+alarm\b", re.I),
}


def alarm_type_from_words(transcript: str) -> str:
    """Return the type the dispatcher said, or "" when that isn't clear.

    A first alarm wins over the others, so an upgraded call still alerts.
    """
    said = [name for name, words in _ALARM_TYPES.items() if words.search(transcript)]
    if FIRST_ALARM in said:
        return FIRST_ALARM
    return said[0] if len(said) == 1 else ""


_SMALL = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_NUMBERS = {word: n for n, word in enumerate(_SMALL)} | {
    word: n * 10 for n, word in enumerate(_TENS, 2)
}
_TENS_WORDS = "|".join(_TENS)
_COUNT = (
    rf"(\d{{1,3}}|(?:{_TENS_WORDS})[\s-]+(?:{'|'.join(_SMALL[1:10])})"
    rf"|{'|'.join(_NUMBERS)})"
)
# "an 89" can come out as "AN89".
_SAID_AGE = re.compile(
    rf"(?:\b|(?<=\ban)){_COUNT}[\s-]+(year|month|week|day)s?[\s-]+old\b", re.I
)
_TYPED_AGE = re.compile(
    r"(\d{1,3})[\s-]*(yo|year|month|week|day)?s?(?:[\s-]+old)?", re.I
)
OLDEST = 120


def _age(count: int, unit: str) -> str:
    if unit != "year":
        return f"{count} {unit}{'' if count == 1 else 's'}"
    return str(count) if count <= OLDEST else ""


def age_from_words(transcript: str) -> str:
    """Return the age said, '83' or '6 months'; "" when none or two were heard."""
    ages = set()
    for count, unit in _SAID_AGE.findall(transcript):
        words = re.split(r"[\s-]+", count.lower())
        number = sum(int(w) if w.isdigit() else _NUMBERS[w] for w in words)
        ages.add(_age(number, unit.lower()))
    return ages.pop() if len(ages) == 1 else ""


def age_from_typing(text: str) -> str | None:
    """Return a typed age the same way, or None when it isn't one."""
    if not text:
        return ""
    found = _TYPED_AGE.fullmatch(text)
    if found is None:
        return None
    unit = (found[2] or "year").lower()
    return _age(int(found[1]), "year" if unit == "yo" else unit) or None


def age_label(age: str) -> str:
    """'83' -> '83 yo', '6 months' -> '6-month-old'."""
    count, _, unit = age.partition(" ")
    return f"{count}-{unit.rstrip('s')}-old" if unit else f"{count} yo" if count else ""


# A room in a care home, or an apartment. "Unit" also names engines, so it counts
# only right after a street.
_ROOM_WORD = r"(room|apartment|apt\.?|suite|lot)"
ROOM = re.compile(
    rf"\b{_ROOM_WORD}\s*(?:number\s+|no\.?\s*|#\s*)?(\d{{1,5}}-?[a-z]?\b|{_COUNT[1:-1]})",
    re.I,
)
_UNIT = re.compile(
    rf"(?P<street>\b(?:{ROAD_TYPES})\b[.,]*)\s+unit\s*(?:number\s+|#\s*)?"
    r"(?P<unit>\d{1,4}-?[a-z]?)\b(?!\s+(?:years?|months?|respon\w*|is|en)\b)",
    re.I,
)
_ROOM_NAMES = {"room": "", "suite": "Suite ", "lot": "Lot "}


def _number(text: str) -> str:
    words = re.split(r"[\s-]+", text.lower())
    if all(word in _NUMBERS for word in words):
        return str(sum(_NUMBERS[word] for word in words))
    return text.upper().replace("-", "")


def rooms_from_words(text: str) -> set[str]:
    """Return every room said: '29', or 'Apt 4' for what isn't a room."""
    return {
        _ROOM_NAMES.get(kind.lower(), "Apt ") + _number(number)
        for kind, number in ROOM.findall(text)
    } | {f"Unit {_number(found['unit'])}" for found in _UNIT.finditer(text)}


def without_room(address: str) -> str:
    """'12 Oak St, Room 3' and '12 Oak St Unit 3' -> '12 Oak St'."""
    return _UNIT.sub(r"\g<street>", ROOM.sub("", address)).strip(" ,")


def tidy_room(text: str) -> str:
    """'room 29' -> '29'; anything else typed stays as it is."""
    found = ROOM.fullmatch(text.strip())
    return rooms_from_words(text).pop() if found else text.strip()


def room_key(room: str) -> str:
    """Return the same key for '29', 'Room 29' and 'Apt 29'."""
    return re.sub(r"[^A-Z0-9]", "", tidy_room(room).split(" ")[-1].upper())


def room_label(room: str) -> str:
    """'29' -> 'Room 29'; 'Apt 4' stays."""
    return f"Room {room}" if room and " " not in room else room


_SEX = {
    "female": re.compile(r"\b(?:female|woman|lady|girl)\b", re.I),
    "male": re.compile(r"\b(?:male|man|gentleman|boy)\b", re.I),
}


def sex_from_words(transcript: str) -> str:
    """Return the one sex said, or "" when none or both were heard."""
    said = [sex for sex, words in _SEX.items() if words.search(transcript)]
    return said[0] if len(said) == 1 else ""


def miles(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Straight-line distance between two (latitude, longitude) points."""
    lat1, lon1, lat2, lon2 = map(radians, (*a, *b))
    h = sin((lat2 - lat1) / 2) ** 2
    h += cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * asin(sqrt(h))


def home_risk(kind: str, distance: float | None, *, sure: bool) -> tuple[str, str]:
    """Return (level, reason): high, watch, none or unknown.

    Anything that can't be placed, or whose address or kind is in doubt, is
    "unknown". Doubt never lowers a risk, and never reads as "none".
    """
    if distance is None:
        return "unknown", "The address couldn't be placed on the map."
    where = f"{distance:.1f} miles from home"
    here = f"{KINDS.get(kind, KINDS['unknown'])[0]}, {where}."
    high, watch = REACH.get(kind, (0.0, 0.0))
    if distance <= high:
        return "high", here
    if distance <= watch:
        return "watch", here
    if kind == "unknown":
        return "unknown", f"The kind of call isn't clear. It is {where}."
    if not sure:
        return "unknown", f"The address may be misheard. As heard, it is {where}."
    return "none", here
