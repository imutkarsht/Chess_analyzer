# SPDX-License-Identifier: GPL-3.0-only
"""Release highlights tour shown once after an application upgrade."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import WHATS_NEW_TOUR_ID, Tour, TourStep
from src.constants import PAGE_SETTINGS
from src.gui.tour import anchors


def _open_settings_card(host: Any, category: str, card_attr: str) -> None:
    if hasattr(host, "stack") and host.stack.currentIndex() != PAGE_SETTINGS:
        if hasattr(host, "sidebar"):
            host.sidebar.set_active(PAGE_SETTINGS)
        if hasattr(host, "_do_switch_page"):
            host._do_switch_page(PAGE_SETTINGS, user_initiated=False)
    sv = getattr(host, "settings_view", None)
    if sv is not None and hasattr(sv, "select_category"):
        sv.select_category(category, getattr(sv, card_attr, None))


def _prep(category: str, card_attr: str):
    return lambda host: _open_settings_card(host, category, card_attr)


TOUR = Tour(
    id=WHATS_NEW_TOUR_ID,
    version=1,
    kind="whats_new",
    title="What's New",
    steps=(
        TourStep(
            id="whats_new.2_7_0.presets",
            title="Stockfish analysis presets",
            body=(
                "Pick Light, Balanced, or Deep under Analysis to tune depth, "
                "time, threads, and Multi-PV together."
            ),
            since="2.7.0",
            target=anchors.settings_analysis_presets,
            prepare=_prep("Analysis", "analysis_preset_settings"),
        ),
        TourStep(
            id="whats_new.2_7_0.appearance",
            title="Themes, accent tint & icon packs",
            body=(
                "Preview Parchment, Nord, Sage, Ember, or High Contrast themes, "
                "customise accent tinting, and switch between Font Awesome and "
                "Phosphor outline icons."
            ),
            since="2.7.0",
            target=anchors.settings_appearance,
            prepare=_prep("Appearance", "theme_accent_settings"),
        ),
        TourStep(
            id="whats_new.2_7_0.motion",
            title="Motion modes & unified tooltips",
            body=(
                "Choose System, Full, Reduced, or Off animations and manage "
                "app-wide tooltips under Window & Layout."
            ),
            since="2.7.0",
            target=anchors.settings_window_layout,
            prepare=_prep("Appearance", "window_layout_settings"),
        ),
        TourStep(
            id="whats_new.2_7_0.tours",
            title="Guided tours & replay",
            body=(
                "Tours are now short, versioned, and replayable from here or "
                "with Ctrl+T on any page."
            ),
            since="2.7.0",
            target=anchors.settings_guided_tours,
            prepare=_prep("About & Links", "tour_settings"),
        ),
    ),
)
