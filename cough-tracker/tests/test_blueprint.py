"""The morning-summary blueprint: shape, share modes and its message templates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import jinja2
import pytest
import yaml

BLUEPRINT = Path(__file__).parent.parent / "blueprints" / "morning-summary.yaml"


class _Input(str):
    """Placeholder for an ``!input`` tag."""


def _load() -> dict[str, Any]:
    class Loader(yaml.SafeLoader):
        pass

    def construct(ld: yaml.SafeLoader, node: yaml.ScalarNode) -> _Input:
        return _Input(ld.construct_scalar(node))

    Loader.add_constructor("!input", construct)
    data: dict[str, Any] = yaml.load(BLUEPRINT.read_text(), Loader=Loader)
    return data


BP = _load()
VARS: dict[str, Any] = BP["actions"][0]["variables"]
ENV = jinja2.Environment(autoescape=False)
ENV.tests["match"] = lambda value, pattern: (
    __import__("re").match(pattern, value) is not None
)
ENV.globals["as_timestamp"] = lambda s: (
    __import__("datetime").datetime.fromisoformat(s).timestamp()
)
ENV.globals["none"] = None

NIGHT: dict[str, Any] = {
    "coughs": 14,
    "episodes": 5,
    "coughs_per_hour": 1.4,
    "listening_minutes": 600,
    "longest_quiet_minutes": 185,
    "end": "2026-12-09T07:02:11-06:00",
    "hourly": [["19:00", 0], ["23:00", 6], ["02:00", 3]],
    "recent": [
        {"coughs": 20, "coughs_per_hour": 2.0},
        {"coughs": 14, "coughs_per_hour": 1.4},
    ],
}


def _render(name: str, ctx: dict[str, Any]) -> str:
    return ENV.from_string(VARS[name]).render(**ctx).strip()


def _ctx(group_input: str = "", share: str = "ask") -> dict[str, Any]:
    ctx: dict[str, Any] = {"trigger": {"to_state": {"attributes": NIGHT}}, "a": NIGHT}
    ctx["recent"] = NIGHT["recent"]
    ctx["previous"] = NIGHT["recent"][-2]
    ctx["busiest"] = ["23:00", 6]
    ctx["hours"] = round(NIGHT["listening_minutes"] / 60, 1)
    ctx["group_input"] = group_input
    ctx["share"] = share
    return ctx


def test_inputs_and_defaults() -> None:
    inputs = BP["blueprint"]["input"]
    assert inputs["share"]["default"] == "ask"
    assert [o["value"] for o in inputs["share"]["selector"]["select"]["options"]] == [
        "ask",
        "always",
        "never",
    ]
    assert inputs["group_notify_actions"]["default"] == ""
    assert BP["mode"] == "restart"  # a new night replaces yesterday's waiting button


def test_message_is_counts_only() -> None:
    msg = _render("message", _ctx())
    assert msg.startswith("14 coughs in 5 episodes over 10.0 h (1.4/h).")
    assert "Longest quiet stretch 3 h 5 min." in msg
    assert "Busiest hour 23:00 (6)." in msg
    assert "Night before: 20" in msg


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", "[]"),
        (
            "notify.mobile_app_a, notify.mobile_app_b",
            "['notify.mobile_app_a', 'notify.mobile_app_b']",
        ),
        (" notify.family ,, light.oops", "['notify.family']"),
    ],
)
def test_group_list(raw: str, expected: str) -> None:
    assert _render("group", _ctx(raw)) == expected


def test_send_button_id_is_per_night() -> None:
    assert _render("send_id", _ctx()) == "COUGH_REPORT_SEND_1796821331"


def test_wait_matches_the_button_and_group_send_is_gated() -> None:
    steps = BP["actions"]
    wait = steps[2]["then"][0]["wait_for_trigger"][0]
    assert wait["event_type"] == "mobile_app_notification_action"
    assert wait["event_data"]["action"] == "{{ send_id }}"
    assert steps[2]["then"][0]["continue_on_timeout"] is False
    assert "share in ['ask', 'always']" in steps[3]["if"][0]["value_template"]
    assert steps[3]["then"][0]["repeat"]["sequence"][0]["action"] == "{{ repeat.item }}"
