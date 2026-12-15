# SPDX-License-Identifier: GPL-3.0-only
"""Analyze workspace tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_ANALYSIS
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    return getattr(host, "current_game", None) is not None


TOUR = Tour(
    id="page.analyze",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.analyze.title"),
    page_index=PAGE_ANALYSIS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.analyze.board",
            title=lambda: tr("tour.page.analyze.board.title"),
            body=lambda: tr("tour.page.analyze.board.body"),
            since=APP_VERSION,
            target=anchors.board_panel,
        ),
        TourStep(
            id="page.analyze.moves",
            title=lambda: tr("tour.page.analyze.moves.title"),
            body=lambda: tr("tour.page.analyze.moves.body"),
            since=APP_VERSION,
            target=anchors.move_list,
        ),
        TourStep(
            id="page.analyze.tabs",
            title=lambda: tr("tour.page.analyze.tabs.title"),
            body=lambda: tr("tour.page.analyze.tabs.body"),
            since=APP_VERSION,
            target=anchors.analysis_panel,
        ),
        TourStep(
            id="page.analyze.playback",
            title=lambda: tr("tour.page.analyze.playback.title"),
            body=lambda: tr("tour.page.analyze.playback.body"),
            since=APP_VERSION,
            target=anchors.playback_controls,
        ),
        TourStep(
            id="page.analyze.explore",
            title=lambda: tr("tour.page.analyze.explore.title"),
            body=lambda: tr("tour.page.analyze.explore.body"),
            since=APP_VERSION,
            target=anchors.explore_button,
        ),
    ),
)
