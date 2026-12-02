# SPDX-License-Identifier: GPL-3.0-only
"""The real page-tour catalogue builds and respects the definition rules."""

from __future__ import annotations

from src.config.tour.registry import MAX_PAGE_STEPS
from src.constants import APP_VERSION, PAGE_NAMES
from src.gui.tour.definitions import TOURS, build_registry


def test_real_registry_builds_without_definition_errors() -> None:
    registry = build_registry()
    assert registry.validate(APP_VERSION) == []


def test_every_page_has_one_tour() -> None:
    registry = build_registry()
    page_indexes = {
        tour.page_index
        for tour in registry.tours("page")
        if tour.id != "page.metrics_drilldown"
    }
    assert page_indexes == set(range(len(PAGE_NAMES)))


def test_page_tours_are_short_and_steps_are_unique() -> None:
    registry = build_registry()
    step_ids = registry.all_step_ids()
    assert len(step_ids) == len(set(step_ids))

    for tour in registry.tours("page"):
        active = registry.active_steps(tour, APP_VERSION)
        assert 1 <= len(active) <= MAX_PAGE_STEPS


def test_all_tours_have_known_kinds() -> None:
    assert {tour.kind for tour in TOURS} == {"page", "journey", "whats_new"}
