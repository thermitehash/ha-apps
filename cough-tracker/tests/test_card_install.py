"""Card registration: one resource, current version, safe upgrade from hand-added copies."""

from __future__ import annotations

from typing import Any

from cough_tracker.card_install import (
    data_url,
    decode_data_url,
    install_card,
    loads_card,
)
from cough_tracker.ha import HomeAssistantError

CARD = 'class C {}\ncustomElements.define("cough-graph-card", C);\n// v0.1.3\n'
OLD = 'class C {}\ncustomElements.define("cough-graph-card", C);\n// v0.1.1\n'
OTHER = data_url('customElements.define("nas-bar-card", X);')


class FakeWs:
    def __init__(self, resources: list[dict[str, Any]], *, fail: bool = False) -> None:
        self.resources = resources
        self.calls: list[dict[str, Any]] = []
        self.fail = fail

    async def __call__(self, msg: dict[str, Any]) -> Any:
        self.calls.append(msg)
        if self.fail:
            raise HomeAssistantError("lovelace/resources: Resources are in YAML mode")
        kind = msg["type"]
        if kind == "lovelace/resources":
            return list(self.resources)
        if kind == "lovelace/resources/create":
            self.resources.append(
                {"id": "new", "type": msg["res_type"], "url": msg["url"]}
            )
        elif kind == "lovelace/resources/update":
            res = next(r for r in self.resources if r["id"] == msg["resource_id"])
            res.update(url=msg["url"], type=msg["res_type"])
        elif kind == "lovelace/resources/delete":
            self.resources = [
                r for r in self.resources if r["id"] != msg["resource_id"]
            ]
        return None


def _card_resources(ws: FakeWs) -> list[dict[str, Any]]:
    return [r for r in ws.resources if loads_card(r["url"])]


def test_data_url_round_trip_and_percent_encoding() -> None:
    assert decode_data_url(data_url(CARD)) == CARD
    assert decode_data_url("data:text/javascript,a%20b") == "a b"
    assert decode_data_url("/local/x.js") is None


def test_loads_card_matches_inline_and_hand_copied_files_only() -> None:
    assert loads_card(data_url(CARD))
    assert loads_card("/local/cough-graph-card.js?v=0.1.1")
    assert not loads_card(OTHER)
    assert not loads_card("/local/community/vacuum-card/vacuum-card.js")


async def test_fresh_install_creates_one_resource() -> None:
    ws = FakeWs([{"id": "nas", "type": "module", "url": OTHER}])
    assert await install_card(ws, CARD) == "registered"
    assert [r["url"] for r in _card_resources(ws)] == [data_url(CARD)]
    assert any(r["id"] == "nas" for r in ws.resources)


async def test_upgrade_updates_the_hand_added_inline_copy_in_place() -> None:
    # Woodbine: card 0.1.1 added by hand as an inline resource.
    ws = FakeWs([{"id": "woodbine", "type": "module", "url": data_url(OLD)}])
    assert await install_card(ws, CARD) == "updated"
    assert _card_resources(ws) == [
        {"id": "woodbine", "type": "module", "url": data_url(CARD)}
    ]


async def test_duplicates_are_removed_so_the_card_loads_once() -> None:
    ws = FakeWs(
        [
            {"id": "a", "type": "module", "url": data_url(CARD)},
            {"id": "b", "type": "module", "url": "/local/cough-graph-card.js?v=0.1.1"},
            {"id": "c", "type": "module", "url": data_url(OLD)},
            {"id": "nas", "type": "module", "url": OTHER},
        ]
    )
    assert await install_card(ws, CARD) == "already current, removed 2 duplicate(s)"
    assert [r["id"] for r in _card_resources(ws)] == ["a"]
    assert any(r["id"] == "nas" for r in ws.resources)


async def test_second_start_changes_nothing() -> None:
    ws = FakeWs([])
    await install_card(ws, CARD)
    ws.calls.clear()
    assert await install_card(ws, CARD) == "already current"
    assert [c["type"] for c in ws.calls] == ["lovelace/resources"]


async def test_yaml_mode_is_reported_not_raised() -> None:
    assert "add it by hand" in await install_card(FakeWs([], fail=True), CARD)
