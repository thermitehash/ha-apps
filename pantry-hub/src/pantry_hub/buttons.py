"""Linking station button settings (firmware 0.5.0): the page and the sheet.

The station is the source of truth. It publishes its settings, retained, on
``pantry_hub/linking/<station>/buttons`` and takes changes on
``.../buttons/set`` (gesture key → action key, ``short_hold_s``,
``long_hold_s``, or ``{"reset": true}``); ``.../buttons/run`` runs one
gesture's action ("Try it"). Its own selects in Home Assistant change the
same settings, so the last write wins and everyone sees the result.

The texts here are shared by the web page and the printed instructions.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any


@dataclass(frozen=True, slots=True)
class Gesture:
    """One button gesture."""

    key: str
    label: str
    how: str


@dataclass(frozen=True, slots=True)
class Action:
    """One button action."""

    key: str
    label: str
    description: str
    note: str = ""


GESTURES: tuple[Gesture, ...] = (
    Gesture("single", "Single press", "press once"),
    Gesture("double", "Double press", "press twice quickly"),
    Gesture("triple", "Triple press", "press three times quickly"),
    Gesture("quadruple", "Quadruple press", "press four times quickly"),
    Gesture("short_hold", "Short hold", "hold until the light turns white"),
    Gesture("long_hold", "Long hold", "hold until the light turns amber"),
)

ACTIONS: tuple[Action, ...] = (
    Action("nothing", "Nothing", "The button does nothing."),
    Action(
        "status",
        "Status check",
        "Flashes green if Wi-Fi, Home Assistant, MQTT and Kroger Restock's last "
        "call are all OK, red if not. Details are in the log and the scanner's "
        "Status check sensor.",
    ),
    Action(
        "unload",
        "Unload on/off",
        "Scan groceries bought somewhere other than Kroger Restock into Pantry "
        "Hub's Just bought. Never touches the Kroger cart.",
    ),
    Action(
        "link",
        "Link tags on/off",
        "Pair RFID tags with products: scan a barcode, then tap the tag.",
        "Needs the RFID reader",
    ),
    Action(
        "stocktake",
        "Stock-take on/off",
        "Count what's already in the pantry, then review and correct Grocy in "
        "Pantry Hub.",
    ),
    Action(
        "print_list",
        "Print grocery list",
        "Prints the Kroger list on the receipt printer.",
        "Prints on the receipt printer every time",
    ),
    Action(
        "print_instructions",
        "Print instructions",
        "Prints a how-to sheet listing the current button settings.",
        "Prints on the receipt printer every time",
    ),
    Action(
        "sync",
        "Sync Kroger cart now",
        "Retries anything queued and rechecks out-of-stock items immediately.",
    ),
    Action(
        "event",
        "Send event to HA",
        "Fires the Home Assistant event esphome.kroger_scanner_button with the "
        "gesture, for your own automations.",
    ),
)

DEFAULTS: dict[str, str] = {
    "single": "status",
    "double": "unload",
    "triple": "link",
    "quadruple": "print_instructions",
    "short_hold": "print_list",
    "long_hold": "stocktake",
}
DEFAULT_SHORT_HOLD_S = 2.0
DEFAULT_LONG_HOLD_S = 5.0
SHORT_HOLD_RANGE = (1.0, 5.0)
LONG_HOLD_RANGE = (2.0, 15.0)
HOLD_GAP_S = 1.0

GESTURE_KEYS = {g.key for g in GESTURES}
ACTION_KEYS = {a.key for a in ACTIONS}
_ACTIONS = {a.key: a for a in ACTIONS}
#: Home Assistant action that prints plain text (Tiny Press); a page setting.
DEFAULT_PRINT_ACTION = "tiny_press.print_text"


def parse_settings(payload: bytes) -> dict[str, Any] | None:
    """Validate a ``.../buttons`` message (None if unusable)."""
    try:
        data = json.loads(payload)
    except UnicodeDecodeError, ValueError:
        return None
    if not isinstance(data, dict):
        return None
    out: dict[str, Any] = {}
    for key in GESTURE_KEYS:
        value = data.get(key)
        out[key] = value if value in ACTION_KEYS else DEFAULTS[key]
    out["short_hold_s"] = _number(data.get("short_hold_s"), DEFAULT_SHORT_HOLD_S)
    out["long_hold_s"] = _number(data.get("long_hold_s"), DEFAULT_LONG_HOLD_S)
    out["rfid"] = data.get("rfid") is True
    version = data.get("version")
    out["version"] = str(version)[:20] if isinstance(version, str) else None
    return out


def _number(value: object, default: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    return float(value)


def hold_times(short_s: float, long_s: float) -> tuple[float, float]:
    """Check hold times like the firmware does (long > short + 1 s)."""
    lo, hi = SHORT_HOLD_RANGE
    if not lo <= short_s <= hi:
        raise ValueError(f"Short hold must be {lo:g}–{hi:g} s")
    lo, hi = LONG_HOLD_RANGE
    if not lo <= long_s <= hi:
        raise ValueError(f"Long hold must be {lo:g}–{hi:g} s")
    if long_s < short_s + HOLD_GAP_S:
        raise ValueError("Long hold must be at least 1 s longer than short hold")
    if (short_s * 2) % 1 or (long_s * 2) % 1:
        raise ValueError("Use steps of 0.5 s")
    return short_s, long_s


def catalogue() -> dict[str, Any]:
    """Gestures and actions for the web page."""
    return {
        "gestures": [{"key": g.key, "label": g.label, "how": g.how} for g in GESTURES],
        "actions": [
            {
                "key": a.key,
                "label": a.label,
                "description": a.description,
                "note": a.note,
            }
            for a in ACTIONS
        ],
        "defaults": dict(DEFAULTS),
    }


def instructions(settings: dict[str, Any] | None) -> tuple[str, str]:
    """Return the how-to sheet (title, text) for the current settings."""
    s = settings or {
        **DEFAULTS,
        "short_hold_s": DEFAULT_SHORT_HOLD_S,
        "long_hold_s": DEFAULT_LONG_HOLD_S,
    }
    short_s = f"{float(s['short_hold_s']):g}"
    long_s = f"{float(s['long_hold_s']):g}"
    hows = {
        "single": "Press once",
        "double": "Press twice",
        "triple": "Press 3 times",
        "quadruple": "Press 4 times",
        "short_hold": f"Hold {short_s} s (white)",
        "long_hold": f"Hold {long_s} s (amber)",
    }
    lines = [
        "NORMAL (LED off)",
        "Scan a barcode: adds it to Kroger list.",
        "  Green = in the cart",
        "  Amber = waiting on stock",
        "  Blue  = needs review",
        "  Red   = error",
        "",
        "BUTTON",
    ]
    used: list[str] = []
    for g in GESTURES:
        action = _ACTIONS[str(s[g.key])]
        lines.append(f"{hows[g.key]}: {action.label}")
        if action.key not in used:
            used.append(action.key)
    lines += [
        "Hold it: white = short hold,",
        "  amber = long hold. Let go to",
        "  choose; earlier does nothing.",
        "",
        "LEAVING A MODE",
        "Press once (cyan flash), or wait:",
        "  link 1 min, unload/stock-take 3 min.",
    ]
    if "unload" in used:
        lines += [
            "",
            "UNLOAD (slow green pulse)",
            "Groceries NOT bought through Kroger",
            "Restock. Scan each item: it goes to",
            "Pantry Hub > Just bought.",
            "Never touches the Kroger cart.",
        ]
    if "stocktake" in used:
        lines += [
            "",
            "STOCK-TAKE (slow amber pulse)",
            "Scan each untagged item in the",
            "pantry, then Finish in Pantry Hub",
            "to review and fix Grocy.",
        ]
    if "unload" in used or "stocktake" in used:
        lines += [
            "  Green = added/counted",
            "  Amber = no product found",
            "  Red   = error",
        ]
    if "link" in used:
        lines += [
            "",
            "LINK TAGS (blue pulse)",
            "Scan a barcode, then tap the tag.",
            "  Green = linked, Magenta = tag",
            "  already linked, Red = error.",
            "No RFID reader: two red blinks.",
        ]
    if "status" in used:
        lines += [
            "",
            "STATUS CHECK",
            "Green = all OK. Red = see the",
            "  scanner's Status check sensor.",
        ]
    lines += ["", "Change the buttons: Pantry Hub >", "  Settings > Scanner buttons."]
    return "Kroger Scanner - how to use", "\n".join(lines)
