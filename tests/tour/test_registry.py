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


def test_valid_page_tour_has_no_errors() -> None:
    registry = TourRegistry((_tour(),))
    assert registry.validate(APP_VERSION) == []


def test_duplicate_tour_ids_are_rejected() -> None:
    registry = TourRegistry()
    registry.register(_tour())
    with pytest.raises(TourDefinitionError):
        registry.register(_tour())


def test_duplicate_step_ids_are_rejected() -> None:
    first = _tour("page.history", steps=(_step("shared.step"),))
    second = _tour(
        "page.settings",
        page_index=4,
        steps=(_step("shared.step"),),
    )
    errors = TourRegistry((first, second)).validate(APP_VERSION)
    assert any("duplicate step ID" in error for error in errors)


def test_page_tours_are_limited_to_five_active_steps() -> None:
    steps = tuple(_step(f"page.history.{index}") for index in range(6))
    errors = TourRegistry((_tour(steps=steps),)).validate(APP_VERSION)
    assert any("max 5" in error for error in errors)


def test_page_index_must_be_valid_and_unique() -> None:
    missing = _tour(page_index=None)
    errors = TourRegistry((missing,)).validate(APP_VERSION)
    assert any("page_index" in error for error in errors)

    first = _tour("page.history", page_index=2)
    second = _tour("page.settings", page_index=2)
    errors = TourRegistry((first, second)).validate(APP_VERSION)
    assert any("already used" in error for error in errors)


def test_metrics_drilldown_may_share_the_metrics_page_index() -> None:
    metrics = _tour("page.metrics", page_index=3)
    drilldown = _tour("page.metrics_drilldown", page_index=3)
    assert TourRegistry((metrics, drilldown)).validate(APP_VERSION) == []


def test_future_since_version_is_rejected() -> None:
    errors = TourRegistry((_tour(steps=(_step("one", since="2.8.0"),)),)).validate(
        APP_VERSION
    )
    assert any("newer than" in error for error in errors)


def test_deprecated_steps_are_filtered_at_their_retirement_version() -> None:
    step = _step("one", deprecated="2.8.0")
    tour = _tour(steps=(step,))
    registry = TourRegistry((tour,))

    assert registry.active_steps(tour, "2.7.0") == (step,)
    assert registry.active_steps(tour, "2.8.0") == ()
    assert is_retired("2.8.0", "2.7.0") is False
    assert is_retired("2.8.0", "2.8.0") is True


def test_page_tour_lookup_and_drilldown_variant() -> None:
    history = _tour("page.history", page_index=2)
    metrics = _tour("page.metrics", page_index=3)
    drilldown = _tour("page.metrics_drilldown", page_index=3)
    registry = TourRegistry((history, metrics, drilldown))

    assert registry.page_tour(2) is history
    assert registry.page_tour(3) is metrics
    assert registry.page_tour(3, drilldown=True) is drilldown
    assert registry.get("page.history") is history
    assert registry.get("missing") is None


def test_all_step_ids_are_listed_across_tours() -> None:
    registry = TourRegistry(
        (
            _tour("page.history", steps=(_step("one"), _step("two"))),
            _tour(
                "page.settings",
                page_index=4,
                steps=(_step("three"),),
            ),
        )
    )
    assert registry.all_step_ids() == ("one", "two", "three")


def test_from_tours_and_kind_filtering() -> None:
    tour = _tour()
    registry = TourRegistry.from_tours((tour,))

    assert registry.tours() == (tour,)
    assert registry.tours("page") == (tour,)
    assert registry.tours("journey") == ()
    assert registry.page_tour(0) is None


def test_empty_tour_id_is_rejected() -> None:
    with pytest.raises(TourDefinitionError):
        TourRegistry().register(_tour(""))


def test_deprecated_tour_has_no_active_steps() -> None:
    tour = _tour(deprecated="2.7.0")
    registry = TourRegistry((tour,))

    assert registry.active_steps(tour, "2.7.0") == ()
    errors = registry.validate("2.7.0")
    assert any("no active steps" in error for error in errors)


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
    )
    bad_tour = _tour(
        "bad.tour",
        version=0,
        kind="mystery",
        deprecated="bad",
        steps=(empty_id, bad_step),
    )
    missing_page = _tour("bad.page", page_index=None)

    errors = TourRegistry((bad_tour, missing_page)).validate(APP_VERSION)
    joined = "\n".join(errors)

    assert "version must be >= 1" in joined
    assert "unknown kind" in joined
    assert "invalid deprecated version" in joined
    assert "page_index is missing" in joined
    assert "step ID must not be empty" in joined
    assert "title must not be empty" in joined
    assert "body must not be empty" in joined
    assert "invalid since version" in joined
    assert "invalid placement" in joined
    assert "target is not callable" in joined
