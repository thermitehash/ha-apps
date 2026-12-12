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


def _ctx(group_input: str = "") -> dict[str, Any]:
    ctx: dict[str, Any] = {"trigger": {"to_state": {"attributes": NIGHT}}, "a": NIGHT}
    ctx["recent"] = NIGHT["recent"]
    ctx["previous"] = NIGHT["recent"][-2]
    ctx["busiest"] = ["23:00", 6]
    ctx["hours"] = round(NIGHT["listening_minutes"] / 60, 1)
    ctx["group_input"] = group_input
    return ctx


def test_inputs_and_defaults() -> None:
    inputs = BP["blueprint"]["input"]
    assert inputs["group_notify_actions"]["default"] == ""
    assert "share" not in inputs  # no Send button: the group gets it automatically
    assert BP["mode"] == "single"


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


def test_group_gets_the_same_text_automatically() -> None:
    steps = BP["actions"]
    assert steps[1]["data"]["message"] == "{{ message }}"
    assert "actions" not in str(steps[1]["data"])  # no button
    group = steps[2]["repeat"]
    assert group["for_each"] == "{{ group }}"
    assert group["sequence"][0]["action"] == "{{ repeat.item }}"
    assert group["sequence"][0]["data"]["message"] == "{{ message }}"
    assert "if" not in steps[2] and "wait_for_trigger" not in str(steps)


def test_restart_is_not_a_new_night() -> None:
    cond = BP["conditions"][0]["value_template"]
    assert "trigger.from_state.state not in ['unknown', 'unavailable']" in cond


def _quiet(rates: list[float], nights: int = 3, rate: float = 1) -> str:
    ctx = _ctx()
    ctx["recent"] = [{"coughs": 5, "coughs_per_hour": r} for r in rates]
    ctx["quiet_nights"] = nights
    ctx["quiet_rate"] = rate
    return _render("quiet_run", ctx)


@pytest.mark.parametrize(
    ("rates", "nights", "expected"),
    [
        ([3.0, 0.5, 0.2, 1.0], 3, "True"),
        ([0.5, 0.2, 1.4], 3, "False"),  # last night wasn't quiet
        ([0.2, 0.1], 3, "False"),  # not enough nights yet
        ([0.0, 0.0, 0.0], 0, "False"),  # 0 = never suggest
    ],
)
def test_quiet_run(rates: list[float], nights: int, expected: str) -> None:
    assert _quiet(rates, nights) == expected


def test_suggestion_goes_to_you_only() -> None:
    inputs = BP["blueprint"]["input"]
    assert inputs["quiet_nights"]["default"] == 3
    assert inputs["quiet_rate"]["default"] == 1
    step = BP["actions"][3]
    assert step["if"][0]["value_template"] == "{{ quiet_run }}"
    assert step["then"][0]["action"] == "notify_action"
    assert "group" not in str(step)
    text = ENV.from_string(VARS["suggestion"]).render(quiet_nights=3, quiet_rate=1)
    assert "3 quiet nights in a row" in text and "Cough detection off" in text
