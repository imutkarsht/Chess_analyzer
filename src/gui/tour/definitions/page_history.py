# SPDX-License-Identifier: GPL-3.0-only
"""Game History page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_HISTORY
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    return bool(getattr(getattr(host, "history_view", None), "games", []))


TOUR = Tour(
    id="page.history",
    version=1,
    kind="page",
    title="History",
    page_index=PAGE_HISTORY,
    ready=_ready,
    steps=(
        TourStep(
            id="page.history.filters",
            title="Search and filters",
            body=(
                "Find games by player, opening, event, or date, then narrow "
                "by result, format, source, or analysis status."
            ),
            since=APP_VERSION,
            target=anchors.history_filters,
        ),
        TourStep(
            id="page.history.games",
            title="Game archive",
            body=(
                "Each card shows accuracy and analysis status. Open a game "
                "to review it or resume a paused analysis."
            ),
            since=APP_VERSION,
            target=anchors.history_games,
        ),
        TourStep(
            id="page.history.import",
            title="Import",
            body=(
                "Import a PGN or CSV archive and choose which games to add "
                "to your local library."
            ),
            since=APP_VERSION,
            target=anchors.history_import,
        ),
        TourStep(
            id="page.history.export",
            title="Export",
            body=(
                "Export analyzed games as annotated PGN, ready for "
                "ChessBase, Lichess Studies, or a backup."
            ),
            since=APP_VERSION,
            target=anchors.history_export,
        ),
    ),
)
