# SPDX-License-Identifier: GPL-3.0-only
"""Analyze workspace tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_ANALYSIS
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    return getattr(host, "current_game", None) is not None


TOUR = Tour(
    id="page.analyze",
    version=1,
    kind="page",
    title="Analyze",
    page_index=PAGE_ANALYSIS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.analyze.board",
            title="Board and evaluation",
            body=(
                "Click any position on the board or a move in the list to "
                "inspect it. The evaluation bar follows the engine."
            ),
            since=APP_VERSION,
            target=anchors.board_panel,
        ),
        TourStep(
            id="page.analyze.moves",
            title="Move list",
            body=(
                "Moves are colour-coded by quality. Select one to see the "
                "engine's best continuation."
            ),
            since=APP_VERSION,
            target=anchors.move_list,
        ),
        TourStep(
            id="page.analyze.tabs",
            title="Analysis tabs",
            body=(
                "Evaluation, Report, Coach, and Tactics each answer a "
                "different question about this game."
            ),
            since=APP_VERSION,
            target=anchors.analysis_panel,
        ),
        TourStep(
            id="page.analyze.playback",
            title="Playback",
            body=(
                "Step with the arrow keys, auto-replay with Space, and use "
                "Follow to stay on the analyzed move."
            ),
            since=APP_VERSION,
            target=anchors.playback_controls,
        ),
        TourStep(
            id="page.analyze.explore",
            title="Explore from here",
            body=(
                "Open the current position in the Explorer to study "
                "continuations and book moves."
            ),
            since=APP_VERSION,
            target=anchors.explore_button,
        ),
    ),
)
