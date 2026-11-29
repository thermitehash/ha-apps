"""Render views.js functions with Node (skipped where Node isn't installed)."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess

import pytest

VIEWS = Path(__file__).resolve().parents[1] / "src/pantry_hub/web/static/views.js"
NODE = shutil.which("node")


def render(function: str, *args: object) -> str:
    if NODE is None:
        pytest.skip("node not installed")
    script = (
        f"import * as V from {json.dumps(VIEWS.as_uri())};"
        f"const args = {json.dumps(args)}.map((a) => a && a.__ui"
        "  ? {noPicture: new Set(), api: {url: (path) => path}} : a);"
        f"process.stdout.write(V[{json.dumps(function)}](...args));"
    )
    out = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return out.stdout


def review_row(**over: object) -> dict[str, object]:
    row: dict[str, object] = {
        "product_id": 1,
        "name": "Salt",
        "counted": 0,
        "tags": 0,
        "target": 0,
        "grocy": 5,
        "difference": -5,
        "scanned": True,
        "applied": "set",
        "tagged_after": 0,
        "to_tag": 0,
        "shortfall": 3,
        "elsewhere": 2,
    }
    row.update(over)
    return row


def test_review_shows_pantry_shortfall() -> None:
    state = {"stocktake": {"phase": "applied", "how": "set", "review": [review_row()]}}
    html = render("stocktakeCard", state)
    assert "Grocy set · Grocy still shows 2 in other locations" in html


def test_review_without_other_locations_says_nothing_more() -> None:
    state = {
        "stocktake": {
            "phase": "applied",
            "how": "set",
            "review": [review_row(shortfall=0, elsewhere=0)],
        }
    }
    html = render("stocktakeCard", state)
    assert "Grocy set" in html and "other locations" not in html


def test_allowance_list_text() -> None:
    state = {
        "now": 1_800_000_000,
        "pictures": {"versions": {}},
        "allowances": [
            {
                "product_id": 7,
                "name": "Cereal",
                "units": 3,
                "sources": ["stocktake"],
                "expires": 1_800_000_000 + 7 * 86400,
                "text": "3 counted units still to tag",
            }
        ],
    }
    ui = {"__ui": True}  # the page's ui object (built in JS)
    html = render("allowanceList", state, ui)
    assert "Waiting for tags · 1" in html
    assert "3 counted units still to tag" in html


def ui() -> dict[str, object]:
    return {"__ui": True}


def tracking_state(quantity: float) -> dict[str, object]:
    return {
        "now": 0,
        "reader": {"online": True},
        "allowances": [],
        "tracking": {"counts": {"rfid": 1, "none": 1}},
        "pantry": {
            "linked_present": 1,
            "products": 2,
            "items": [
                {
                    "product_id": 1,
                    "name": "Beans",
                    "quantity": 1,
                    "since": None,
                    "tracking": "rfid",
                },
                {
                    "product_id": 2,
                    "name": "Salt",
                    "quantity": quantity,
                    "since": None,
                    "tracking": "none",
                },
            ],
        },
    }


def test_no_tags_row_has_label_and_manual_buttons() -> None:
    script_ui = {"__ui": True}
    html = render_ui("pantryItems", tracking_state(2), script_ui, filter_="all")
    assert 'class="mode-label">No tags' in html
    assert 'data-op="consume"' in html and 'data-op="used_up"' in html
    assert "Use items" in html
    assert 'aria-pressed="true">All' in html


def test_used_up_no_tags_row_only_under_its_filter() -> None:
    assert "Salt" not in render_ui(
        "pantryItems", tracking_state(0), ui(), filter_="all"
    )
    html = render_ui("pantryItems", tracking_state(0), ui(), filter_="none")
    assert "Salt" in html and "Beans" not in html
    assert "Salt" not in render_ui(
        "pantryItems", tracking_state(3), ui(), filter_="rfid"
    )


def render_ui(
    function: str, state: dict[str, object], _ui: object, *, filter_: str
) -> str:
    if NODE is None:
        pytest.skip("node not installed")
    script = (
        f"import * as V from {json.dumps(VIEWS.as_uri())};"
        "const ui = {noPicture: new Set(), bulk: new Set(), api: {url: (p) => p},"
        f" pantryFilter: {json.dumps(filter_)}}};"
        f"process.stdout.write(V[{json.dumps(function)}]({json.dumps(state)}, ui));"
    )
    out = subprocess.run(
        [NODE, "--input-type=module", "-e", script],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return out.stdout


def buttons_state(**settings_over: object) -> dict[str, object]:
    from pantry_hub import buttons

    st: dict[str, object] = {
        **buttons.DEFAULTS,
        "short_hold_s": 2.0,
        "long_hold_s": 5.0,
        "rfid": False,
        "version": "0.5.0",
    }
    st.update(settings_over)
    return {
        "buttons": {
            "station": "kroger_scanner",
            "settings": st,
            "print_action": "tiny_press.print_text",
            **buttons.catalogue(),
        }
    }


def test_scanner_buttons_rows() -> None:
    html = render("scannerButtons", buttons_state())
    assert html.count('data-change="button-set"') == 6
    assert "Double press" in html and "press twice quickly" in html
    assert "hold 2.0 s, until the light turns white" in html or "hold 2 s" in html
    # The selected action's description and notes.
    assert 'value="unload" selected' in html
    assert "Never touches the Kroger cart." in html
    assert "Needs the RFID reader — not detected" in html
    assert html.count("Prints on the receipt printer every time") == 2
    assert html.count(">Try it</button>") == 6
    assert "Reset to defaults" in html and "data-confirm=" in html
    assert "a single press inside Unload, Link tags or Stock-take leaves it" in html


def test_scanner_buttons_changes_and_waiting() -> None:
    html = render(
        "scannerButtons", buttons_state(triple="nothing", rfid=True, long_hold="link")
    )
    assert 'value="nothing" selected' in html
    assert "Needs the RFID reader — detected" in html
    assert "The button does nothing." in html
    # "Nothing" can't be tried.
    assert 'data-gesture="triple" disabled' in html
    waiting = buttons_state()
    waiting["buttons"]["settings"] = None  # type: ignore[index]
    html = render("scannerButtons", waiting)
    assert "Waiting for the kroger_scanner scanner" in html
    assert 'data-change="button-set"' not in html
