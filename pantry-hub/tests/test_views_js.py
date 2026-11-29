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
