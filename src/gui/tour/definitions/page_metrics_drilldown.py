# SPDX-License-Identifier: GPL-3.0-only
"""Performance dashboard drill-down tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_METRICS
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    view = getattr(getattr(host, "metrics_view", None), "drill_down_view", None)
    return bool(view is not None and getattr(view, "items", []))


TOUR = Tour(
    id="page.metrics_drilldown",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.metrics_drilldown.title"),
    page_index=PAGE_METRICS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.metrics_drilldown.back",
            title=lambda: tr("tour.page.metrics_drilldown.back.title"),
            body=lambda: tr("tour.page.metrics_drilldown.back.body"),
            since=APP_VERSION,
            target=anchors.drilldown_back,
        ),
        TourStep(
            id="page.metrics_drilldown.badge",
            title=lambda: tr("tour.page.metrics_drilldown.badge.title"),
            body=lambda: tr("tour.page.metrics_drilldown.badge.body"),
            since=APP_VERSION,
            target=anchors.drilldown_badge,
        ),
        TourStep(
            id="page.metrics_drilldown.positions",
            title=lambda: tr("tour.page.metrics_drilldown.positions.title"),
            body=lambda: tr("tour.page.metrics_drilldown.positions.body"),
            since=APP_VERSION,
            target=anchors.drilldown_positions,
        ),
        TourStep(
            id="page.metrics_drilldown.pagination",
            title=lambda: tr("tour.page.metrics_drilldown.pagination.title"),
            body=lambda: tr("tour.page.metrics_drilldown.pagination.body"),
            since=APP_VERSION,
            target=anchors.drilldown_pagination,
        ),
    ),
)
