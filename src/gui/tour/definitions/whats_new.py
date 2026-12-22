# SPDX-License-Identifier: GPL-3.0-only
"""Release highlights tour shown once after an application upgrade."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import WHATS_NEW_TOUR_ID, Tour, TourStep
from src.constants import PAGE_EXPLORER, PAGE_HISTORY, PAGE_SETTINGS
from src.gui.tour import anchors
from src.i18n import tr


def _open_page(host: Any, page_index: int) -> None:
    if hasattr(host, "stack") and host.stack.currentIndex() != page_index:
        if hasattr(host, "sidebar"):
            host.sidebar.set_active(page_index)
        if hasattr(host, "_do_switch_page"):
            host._do_switch_page(page_index, user_initiated=False)


def _open_settings_card(
    host: Any, category: str, card_attr: str, *, require_advanced: bool = False
) -> None:
    _open_page(host, PAGE_SETTINGS)
    sv = getattr(host, "settings_view", None)
    if sv is None:
        return
    if require_advanced and getattr(sv, "_mode", "basic") != "advanced":
        sv._mode = "advanced"
        if hasattr(sv, "_apply_mode"):
            sv._apply_mode()
        if hasattr(sv, "_update_mode_toggle_text"):
            sv._update_mode_toggle_text()
    if hasattr(sv, "select_category"):
        sv.select_category(category, getattr(sv, card_attr, None))


def _prep(category: str, card_attr: str, *, require_advanced: bool = False):
    return lambda host: _open_settings_card(
        host, category, card_attr, require_advanced=require_advanced
    )


def _prep_page(page_index: int):
    return lambda host: _open_page(host, page_index)


TOUR = Tour(
    id=WHATS_NEW_TOUR_ID,
    version=1,
    kind="whats_new",
    title=lambda: tr("tour.whats_new.title"),
    steps=(
        TourStep(
            id="whats_new.2_8_0.display_language",
            title=lambda: tr("tour.whats_new.2_8_0.display_language.title"),
            body=lambda: tr("tour.whats_new.2_8_0.display_language.body"),
            since="2.8.0",
            target=anchors.settings_display,
            prepare=_prep("Appearance", "display_settings"),
        ),
        TourStep(
            id="whats_new.2_8_0.board_sound",
            title=lambda: tr("tour.whats_new.2_8_0.board_sound.title"),
            body=lambda: tr("tour.whats_new.2_8_0.board_sound.body"),
            since="2.8.0",
            target=anchors.settings_board_pieces,
            prepare=_prep("Board & Sound", "board_pieces_settings"),
        ),
        TourStep(
            id="whats_new.2_8_0.polyglot",
            title=lambda: tr("tour.whats_new.2_8_0.polyglot.title"),
            body=lambda: tr("tour.whats_new.2_8_0.polyglot.body"),
            since="2.8.0",
            target=anchors.settings_book,
            prepare=_prep("Analysis", "book_settings", require_advanced=True),
        ),
        TourStep(
            id="whats_new.2_8_0.history_org",
            title=lambda: tr("tour.whats_new.2_8_0.history_org.title"),
            body=lambda: tr("tour.whats_new.2_8_0.history_org.body"),
            since="2.8.0",
            target=anchors.history_filters,
            prepare=_prep_page(PAGE_HISTORY),
        ),
        TourStep(
            id="whats_new.2_8_0.opening_source",
            title=lambda: tr("tour.whats_new.2_8_0.opening_source.title"),
            body=lambda: tr("tour.whats_new.2_8_0.opening_source.body"),
            since="2.8.0",
            target=anchors.explorer_book_source,
            prepare=_prep_page(PAGE_EXPLORER),
        ),
    ),
)
