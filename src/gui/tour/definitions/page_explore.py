# SPDX-License-Identifier: GPL-3.0-only
"""Explorer page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_EXPLORER
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    return True


TOUR = Tour(
    id="page.explore",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.explore.title"),
    page_index=PAGE_EXPLORER,
    ready=_ready,
    steps=(
        TourStep(
            id="page.explore.opening",
            title=lambda: tr("tour.page.explore.opening.title"),
            body=lambda: tr("tour.page.explore.opening.body"),
            since=APP_VERSION,
            target=anchors.explorer_header,
        ),
        TourStep(
            id="page.explore.board",
            title=lambda: tr("tour.page.explore.board.title"),
            body=lambda: tr("tour.page.explore.board.body"),
            since=APP_VERSION,
            target=anchors.explorer_board,
        ),
        TourStep(
            id="page.explore.book",
            title=lambda: tr("tour.page.explore.book.title"),
            body=lambda: tr("tour.page.explore.book.body"),
            since=APP_VERSION,
            target=anchors.explorer_book_toggle,
        ),
        TourStep(
            id="page.explore.classify",
            title=lambda: tr("tour.page.explore.classify.title"),
            body=lambda: tr("tour.page.explore.classify.body"),
            since=APP_VERSION,
            target=anchors.explorer_classify_toggle,
        ),
        TourStep(
            id="page.explore.tools",
            title=lambda: tr("tour.page.explore.tools.title"),
            body=lambda: tr("tour.page.explore.tools.body"),
            since=APP_VERSION,
            target=anchors.explorer_board_tools,
        ),
    ),
)
