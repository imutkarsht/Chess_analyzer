# SPDX-License-Identifier: GPL-3.0-only
"""Settings page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_SETTINGS
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    return True


TOUR = Tour(
    id="page.settings",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.settings.title"),
    page_index=PAGE_SETTINGS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.settings.categories",
            title=lambda: tr("tour.page.settings.categories.title"),
            body=lambda: tr("tour.page.settings.categories.body"),
            since=APP_VERSION,
            target=anchors.settings_categories,
        ),
        TourStep(
            id="page.settings.search",
            title=lambda: tr("tour.page.settings.search.title"),
            body=lambda: tr("tour.page.settings.search.body"),
            since=APP_VERSION,
            target=anchors.settings_search,
        ),
        TourStep(
            id="page.settings.mode",
            title=lambda: tr("tour.page.settings.mode.title"),
            body=lambda: tr("tour.page.settings.mode.body"),
            since=APP_VERSION,
            target=anchors.settings_mode_toggle,
        ),
        TourStep(
            id="page.settings.options",
            title=lambda: tr("tour.page.settings.options.title"),
            body=lambda: tr("tour.page.settings.options.body"),
            since=APP_VERSION,
            target=anchors.settings_options,
        ),
        TourStep(
            id="page.settings.save",
            title=lambda: tr("tour.page.settings.save.title"),
            body=lambda: tr("tour.page.settings.save.body"),
            since=APP_VERSION,
            target=anchors.settings_save,
        ),
    ),
)
