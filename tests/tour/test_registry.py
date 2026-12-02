# SPDX-License-Identifier: GPL-3.0-only
"""Tour definition validation, lookup, and deprecation rules."""

from __future__ import annotations

import pytest

from src.config.tour.registry import (
    Tour,
    TourDefinitionError,
    TourRegistry,
    TourStep,
    is_retired,
)

APP_VERSION = "2.7.0"


def _step(step_id: str, **overrides) -> TourStep:
    values = {
        "id": step_id,
        "title": "Title",
        "body": "Body",
        "since": APP_VERSION,
    }
    values.update(overrides)
    return TourStep(**values)


def _tour(
    tour_id: str = "page.history",
    *,
    version: int = 1,
    page_index: int = 2,
    kind: str = "page",
    steps: tuple[TourStep, ...] | None = None,
    **overrides,
) -> Tour:
    return Tour(
        id=tour_id,
        version=version,
        kind=kind,
        page_index=page_index,
        steps=steps or (_step(f"{tour_id}.one"),),
        **overrides,
    )


def test_registry_registration_and_lookup() -> None:
    history = _tour("page.history", page_index=2, steps=(_step("one"), _step("two")))
    metrics = _tour("page.metrics", page_index=3, steps=(_step("three"),))
    drilldown = _tour("page.metrics_drilldown", page_index=3, steps=(_step("four"),))
    registry = TourRegistry.from_tours((history, metrics, drilldown))

    assert registry.validate(APP_VERSION) == []
    assert registry.tours() == (history, metrics, drilldown)
    assert registry.tours("journey") == ()
    assert registry.page_tour(2) is history
    assert registry.page_tour(3, drilldown=True) is drilldown
    assert registry.page_tour(0) is None
    assert registry.get("page.history") is history
    assert registry.get("missing") is None
    assert registry.all_step_ids() == ("one", "two", "three", "four")

    with pytest.raises(TourDefinitionError):
        registry.register(_tour("page.history"))
    with pytest.raises(TourDefinitionError):
        TourRegistry().register(_tour(""))


def test_deprecated_steps_and_tours_are_filtered() -> None:
    step = _step("one", deprecated="2.8.0")
    tour = _tour(steps=(step,))
    retired_tour = _tour("page.old", page_index=4, deprecated="2.7.0")
    registry = TourRegistry((tour, retired_tour))

    assert registry.active_steps(tour, "2.7.0") == (step,)
    assert registry.active_steps(tour, "2.8.0") == ()
    assert registry.active_steps(retired_tour, "2.7.0") == ()
    assert is_retired("2.8.0", "2.7.0") is False
    assert is_retired("2.8.0", "2.8.0") is True
    assert any("no active steps" in err for err in registry.validate("2.7.0"))


def test_start_requires_whats_new_filtering_and_cap() -> None:
    from src.config.tour.registry import WHATS_NEW_TOUR_ID

    steps = tuple(_step(f"wn.{i}", since="2.7.0") for i in range(7))
    old_step = _step("wn.old", since="2.6.0")
    wn_tour = _tour(
        WHATS_NEW_TOUR_ID,
        kind="whats_new",
        page_index=None,
        steps=(old_step, *steps),
    )
    registry = TourRegistry((wn_tour,))

    assert registry.whats_new_steps("2.7.0", "2.7.0") == ()
    selected = registry.whats_new_steps("2.6.0", "2.7.0", seen_steps={"wn.0": "2.7.0"})
    assert [s.id for s in selected] == ["wn.1", "wn.2", "wn.3", "wn.4", "wn.5"]
    assert len(registry.whats_new_steps("2.6.0", "2.7.0", include_seen=True)) == 5


def test_validate_reports_malformed_tour_and_step_metadata() -> None:
    empty_id = _step("")
    bad_step = _step(
        "bad.step",
        title=" ",
        body="",
        since="not-a-version",
        deprecated="also-bad",
        placement="diagonal",
        target="not-callable",
        prepare="not-callable",
        action="not-callable",
    )
    future_step = _step("future.step", since="2.8.0")
    bad_tour = _tour(
        "bad.tour",
        version=0,
        kind="mystery",
        deprecated="bad",
        steps=(empty_id, bad_step, future_step),
    )
    too_many = _tour(
        "page.big",
        page_index=1,
        steps=(
            _step("dup.step"),
            *( _step(f"page.big.{i}") for i in range(5) ),
        ),
    )
    dup_owner = _tour("page.dup", page_index=1, steps=(_step("dup.step"),))
    missing_page = _tour("bad.page", page_index=None)

    errors = TourRegistry((bad_tour, too_many, dup_owner, missing_page)).validate(
        APP_VERSION
    )
    joined = "\n".join(errors)

    assert "version must be >= 1" in joined
    assert "unknown kind" in joined
    assert "invalid deprecated version" in joined
    assert "page_index is missing" in joined
    assert "already used" in joined
    assert "max 5" in joined
    assert "duplicate step ID" in joined
    assert "newer than" in joined
    assert "step ID must not be empty" in joined
    assert "title must not be empty" in joined
    assert "body must not be empty" in joined
    assert "invalid since version" in joined
    assert "invalid placement" in joined
    assert "target is not callable" in joined
    assert "prepare is not callable" in joined
    assert "action is not callable" in joined
