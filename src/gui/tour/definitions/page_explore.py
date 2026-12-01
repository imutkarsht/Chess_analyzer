# SPDX-License-Identifier: GPL-3.0-only
"""Explorer page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_EXPLORER
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    return True


TOUR = Tour(
    id="page.explore",
    version=1,
    kind="page",
    title="Explorer",
    page_index=PAGE_EXPLORER,
    ready=_ready,
    steps=(
        TourStep(
            id="page.explore.opening",
            title="Opening recognition",
            body=(
                "The header names the current opening and its ECO code as "
                "you move through the line."
            ),
            since=APP_VERSION,
            target=anchors.explorer_header,
        ),
        TourStep(
            id="page.explore.board",
            title="Sandbox board",
            body=(
                "Play moves freely to test ideas. The engine evaluates each "
                "position without changing your analyzed game."
            ),
            since=APP_VERSION,
            target=anchors.explorer_board,
        ),
        TourStep(
            id="page.explore.book",
            title="Book moves",
            body=(
                "Book Moves shows master and Lichess continuations with "
                "win, draw, and loss rates."
            ),
            since=APP_VERSION,
            target=anchors.explorer_book_toggle,
        ),
        TourStep(
            id="page.explore.classify",
            title="Move classification",
            body=(
                "Classify Moves adds quality badges to the moves you try in "
                "the sandbox."
            ),
            since=APP_VERSION,
            target=anchors.explorer_classify_toggle,
        ),
        TourStep(
            id="page.explore.tools",
            title="Board tools",
            body=(
                "Flip the board, copy the FEN, or copy the PGN from the "
                "toolbar."
            ),
            since=APP_VERSION,
            target=anchors.explorer_board_tools,
        ),
    ),
)
