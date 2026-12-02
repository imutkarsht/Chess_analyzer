# SPDX-License-Identifier: GPL-3.0-only
"""Performance dashboard tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_METRICS
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    mv = getattr(host, "metrics_view", None)
    if mv is None or not getattr(mv, "usernames", []):
        return False
    stacked = getattr(mv, "stacked_widget", None)
    if stacked is not None and stacked.currentIndex() != 0:
        return False
    return any(
        getattr(mv, attr, None) is not None and getattr(mv, attr).isVisible()
        for attr in ("stats_container", "charts_container")
    )


TOUR = Tour(
    id="page.metrics",
    version=1,
    kind="page",
    title="Performance dashboard",
    page_index=PAGE_METRICS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.metrics.dashboard",
            title="Your dashboard",
            body=(
                "Stats are built from analyzed games for your Chess.com and "
                "Lichess usernames."
            ),
            since=APP_VERSION,
            target=anchors.metrics_dashboard,
        ),
        TourStep(
            id="page.metrics.refresh",
            title="Refresh",
            body=(
                "Stats recalculate when new games are analyzed. Refresh "
                "forces a fresh pass."
            ),
            since=APP_VERSION,
            target=anchors.metrics_refresh,
        ),
        TourStep(
            id="page.metrics.filters",
            title="Filters",
            body=(
                "Slice the dashboard by colour, format, source, and time "
                "period."
            ),
            since=APP_VERSION,
            target=anchors.metrics_filters,
        ),
        TourStep(
            id="page.metrics.overview",
            title="Performance overview",
            body=(
                "Total games, win rate, accuracy, blunders per game, and "
                "clean games. Click the tactical cards to drill down."
            ),
            since=APP_VERSION,
            target=anchors.metrics_stats,
        ),
        TourStep(
            id="page.metrics.charts",
            title="Trends and patterns",
            body=(
                "Accuracy, phases, endings, move quality, tactics, openings, "
                "and AI Coach insights live here."
            ),
            since=APP_VERSION,
            target=anchors.metrics_charts,
        ),
    ),
)
