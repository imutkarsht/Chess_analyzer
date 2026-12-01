# SPDX-License-Identifier: GPL-3.0-only
"""Performance dashboard drill-down tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_METRICS
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    view = getattr(getattr(host, "metrics_view", None), "drill_down_view", None)
    return bool(view is not None and getattr(view, "items", []))


TOUR = Tour(
    id="page.metrics_drilldown",
    version=1,
    kind="page",
    title="Dashboard drill-down",
    page_index=PAGE_METRICS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.metrics_drilldown.back",
            title="Back to the dashboard",
            body="Return to the full performance overview at any time.",
            since=APP_VERSION,
            target=anchors.drilldown_back,
        ),
        TourStep(
            id="page.metrics_drilldown.badge",
            title="What you are inspecting",
            body=(
                "The badge names the metric or pattern and shows how many "
                "occurrences were found."
            ),
            since=APP_VERSION,
            target=anchors.drilldown_badge,
        ),
        TourStep(
            id="page.metrics_drilldown.positions",
            title="Position cards",
            body=(
                "Each card shows the position, opponent, played move, and "
                "engine verdict. Open one to jump to that move."
            ),
            since=APP_VERSION,
            target=anchors.drilldown_positions,
        ),
        TourStep(
            id="page.metrics_drilldown.pagination",
            title="Pagination",
            body="Browse larger result sets ten positions at a time.",
            since=APP_VERSION,
            target=anchors.drilldown_pagination,
        ),
    ),
)
