# SPDX-License-Identifier: GPL-3.0-only
"""Game History page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_HISTORY
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    hv = getattr(host, "history_view", None)
    if hv is None or not getattr(hv, "games", []):
        return False
    page_stack = getattr(hv, "page_stack", None)
    history_page = getattr(hv, "history_page", None)
    if page_stack is not None and history_page is not None:
        return page_stack.currentWidget() is history_page
    return True


TOUR = Tour(
    id="page.history",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.history.title"),
    page_index=PAGE_HISTORY,
    ready=_ready,
    steps=(
        TourStep(
            id="page.history.filters",
            title=lambda: tr("tour.page.history.filters.title"),
            body=lambda: tr("tour.page.history.filters.body"),
            since=APP_VERSION,
            target=anchors.history_filters,
        ),
        TourStep(
            id="page.history.games",
            title=lambda: tr("tour.page.history.games.title"),
            body=lambda: tr("tour.page.history.games.body"),
            since=APP_VERSION,
            target=anchors.history_first_game,
        ),
        TourStep(
            id="page.history.import",
            title=lambda: tr("tour.page.history.import.title"),
            body=lambda: tr("tour.page.history.import.body"),
            since=APP_VERSION,
            target=anchors.history_import,
        ),
        TourStep(
            id="page.history.batch",
            title=lambda: tr("tour.page.history.batch.title"),
            body=lambda: tr("tour.page.history.batch.body"),
            since=APP_VERSION,
            target=anchors.history_batch,
        ),
        TourStep(
            id="page.history.export",
            title=lambda: tr("tour.page.history.export.title"),
            body=lambda: tr("tour.page.history.export.body"),
            since=APP_VERSION,
            target=anchors.history_export,
        ),
    ),
)
