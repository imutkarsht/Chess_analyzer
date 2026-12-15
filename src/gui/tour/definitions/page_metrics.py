# SPDX-License-Identifier: GPL-3.0-only
"""Performance dashboard tour."""

from __future__ import annotations

from typing import Any

from PyQt6 import sip

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_METRICS
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    mv = getattr(host, "metrics_view", None)
    if mv is None or sip.isdeleted(mv) or not getattr(mv, "usernames", []):
        return False
    stacked = getattr(mv, "stacked_widget", None)
    if stacked is not None and (sip.isdeleted(stacked) or stacked.currentIndex() != 0):
        return False
    return (
        anchors.metrics_stats(host) is not None
        or anchors.metrics_charts(host) is not None
    )


TOUR = Tour(
    id="page.metrics",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.metrics.title"),
    page_index=PAGE_METRICS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.metrics.dashboard",
            title=lambda: tr("tour.page.metrics.dashboard.title"),
            body=lambda: tr("tour.page.metrics.dashboard.body"),
            since=APP_VERSION,
            target=anchors.metrics_dashboard,
        ),
        TourStep(
            id="page.metrics.refresh",
            title=lambda: tr("tour.page.metrics.refresh.title"),
            body=lambda: tr("tour.page.metrics.refresh.body"),
            since=APP_VERSION,
            target=anchors.metrics_refresh,
        ),
        TourStep(
            id="page.metrics.filters",
            title=lambda: tr("tour.page.metrics.filters.title"),
            body=lambda: tr("tour.page.metrics.filters.body"),
            since=APP_VERSION,
            target=anchors.metrics_filters,
        ),
        TourStep(
            id="page.metrics.overview",
            title=lambda: tr("tour.page.metrics.overview.title"),
            body=lambda: tr("tour.page.metrics.overview.body"),
            since=APP_VERSION,
            target=anchors.metrics_stats,
        ),
        TourStep(
            id="page.metrics.charts",
            title=lambda: tr("tour.page.metrics.charts.title"),
            body=lambda: tr("tour.page.metrics.charts.body"),
            since=APP_VERSION,
            target=anchors.metrics_charts,
        ),
    ),
)
