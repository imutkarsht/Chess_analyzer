# SPDX-License-Identifier: GPL-3.0-only
"""Settings page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_SETTINGS
from src.gui.tour import anchors


def _ready(host: Any) -> bool:
    return True


TOUR = Tour(
    id="page.settings",
    version=1,
    kind="page",
    title="Settings",
    page_index=PAGE_SETTINGS,
    ready=_ready,
    steps=(
        TourStep(
            id="page.settings.categories",
            title="Settings sections",
            body=(
                "Pick a section from the rail. Analysis, Appearance, AI "
                "Coach, Integrations, Data, Keyboard, and About each hold "
                "related options."
            ),
            since=APP_VERSION,
            target=anchors.settings_categories,
        ),
        TourStep(
            id="page.settings.search",
            title="Search settings",
            body="Type a word such as engine, theme, or cache to jump straight to it.",
            since=APP_VERSION,
            target=anchors.settings_search,
        ),
        TourStep(
            id="page.settings.mode",
            title="Basic and Advanced",
            body=(
                "Basic keeps the common options. Advanced reveals engine "
                "tuning, cache limits, and other fine-grained controls."
            ),
            since=APP_VERSION,
            target=anchors.settings_mode_toggle,
        ),
        TourStep(
            id="page.settings.options",
            title="Options panel",
            body=(
                "The selected section's cards appear here. Changes marked "
                "live apply immediately."
            ),
            since=APP_VERSION,
            target=anchors.settings_options,
        ),
        TourStep(
            id="page.settings.save",
            title="Save settings",
            body=(
                "Save applies pending changes and validates the engine path. "
                "Live controls have already taken effect."
            ),
            since=APP_VERSION,
            target=anchors.settings_save,
        ),
    ),
)
