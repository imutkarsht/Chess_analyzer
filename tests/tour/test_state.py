# SPDX-License-Identifier: GPL-3.0-only
"""Version gates, persistence shape, and legacy tour migration."""

from __future__ import annotations

from types import SimpleNamespace

from src.config.tour.state import (
    TourState,
    migrate_state,
    parse_version,
    record_completed,
    record_dismissed,
    should_autostart,
    state_from_legacy,
    version_gt,
)


def _tour(tour_id: str = "page.history", version: int = 1):
    return SimpleNamespace(id=tour_id, version=version)


def test_version_parser_orders_numerically() -> None:
    assert version_gt("2.10.0", "2.9.9")
    assert version_gt("2.7.1", "2.7")
    assert not version_gt("2.7", "2.7.0")
    assert parse_version("2.7.0") == (2, 7, 0)
    assert parse_version("v2.7.0-beta") == (2, 7, 0)
    assert parse_version(None) == (0,)


def test_auto_start_requires_a_newer_version() -> None:
    tour = _tour(version=1)
    state = TourState()

    assert should_autostart(tour, state) is True

    record_completed(tour, state)
    assert should_autostart(tour, state) is False

    tour_v2 = _tour(version=2)
    assert should_autostart(tour_v2, state) is True

    record_dismissed(tour_v2, state)
    assert should_autostart(tour_v2, state) is False
    assert should_autostart(_tour(version=3), state) is True


def test_completion_and_dismissal_keep_the_highest_version() -> None:
    state = TourState()
    record_completed(_tour(version=2), state)
    record_completed(_tour(version=1), state)
    assert state.completed["page.history"] == 2

    record_dismissed(_tour(version=2), state)
    record_dismissed(_tour(version=3), state)
    assert state.dismissed["page.history"] == 3


def test_unknown_ids_and_keys_are_preserved() -> None:
    raw = {
        "schema": 1,
        "completed": {"page.history": 1, "future.tour": 4},
        "dismissed": {"page.settings": 2},
        "future_key": {"keep": True},
    }

    state, changed = migrate_state(raw)

    assert changed is False
    assert state.completed["future.tour"] == 4
    assert state.extra == {"future_key": {"keep": True}}
    assert state.to_dict() == raw


def test_sparse_and_invalid_state_is_normalized() -> None:
    sparse, changed = migrate_state({"schema": 1, "completed": {"page.history": 1}})
    assert changed is True
    assert sparse.dismissed == {}
    assert sparse.to_dict()["dismissed"] == {}

    malformed, changed = migrate_state("not-a-map")
    assert changed is True
    assert malformed.schema == 1
    assert malformed.to_dict()["completed"] == {}

    future, changed = migrate_state(
        {"schema": 9, "completed": {}, "dismissed": {}}
    )
    assert changed is False
    assert future.schema == 9


def test_legacy_seen_pages_map_to_completed_tours() -> None:
    state = state_from_legacy(
        {
            "0": True,
            "2": True,
            "metrics_drill_down": True,
            "settings": False,
            "unknown-key": True,
        }
    )

    assert state.completed == {
        "page.analyze": 1,
        "page.history": 1,
        "page.metrics_drilldown": 1,
    }
    assert state.dismissed == {}


def test_version_maps_drop_invalid_keys_and_values() -> None:
    state, _changed = migrate_state(
        {
            "schema": True,
            "completed": {"": 1, "bad": "nope", "negative": -1, "ok": 2},
            "dismissed": {"also-ok": "3"},
        }
    )

    assert state.schema == 1
    assert state.completed == {"ok": 2}
    assert state.dismissed == {"also-ok": 3}
    assert state_from_legacy(None).completed == {}
