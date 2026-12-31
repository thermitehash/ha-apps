"""What the app couldn't work out from a page, and should ask about."""

from __future__ import annotations

from .calls import KINDS
from .store import Call

NO_SPEECH = "No speech was heard in the recording."
NEEDS = {
    "address": "What is the address?",
    "address_sure": "Is the address right?",
    "place": "Where is it? The address wasn't found on the map.",
    "nature": "What happened?",
    "kind": "What kind of call is it?",
    "severity": "Which level was said? Or tick No EMD.",
}


def needs(call: Call, *, mapped: bool) -> list[str]:
    """Return the NEEDS to ask about. Each is asked once.

    ``mapped`` is whether addresses are looked up at all.
    """
    if call.status != "done" and call.error != NO_SPEECH:
        return []
    placed = call.latitude is not None or "point" in call.corrected
    by_hand = "point" in call.corrected
    asked = {
        "address": not call.address and not by_hand,
        "address_sure": bool(call.address) and not call.address_sure and not by_hand,
        "place": mapped and bool(call.address) and call.address_sure and not placed,
        "nature": not call.nature or call.lacks_card,
        "kind": call.kind not in KINDS or call.kind == "unknown",
        "severity": call.kind == "medical" and not call.severity,
    }
    return [name for name in NEEDS if asked[name] and name not in call.checked]
