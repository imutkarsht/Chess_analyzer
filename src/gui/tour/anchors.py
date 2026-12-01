# SPDX-License-Identifier: GPL-3.0-only
"""Target providers for tour steps.

Every provider accepts the window host and returns a visible widget, or
``None`` when the feature is absent, hidden, or deleted. Returning ``None`` is
the contract that lets a tour skip a step instead of crashing.
"""

from __future__ import annotations

from typing import Any

from PyQt6 import sip
from PyQt6.QtWidgets import QWidget


def _visible(widget: Any) -> QWidget | None:
    if not isinstance(widget, QWidget) or sip.isdeleted(widget):
        return None
    if not widget.isVisible():
        return None
    return widget


def _widget(host: Any, *path: str) -> QWidget | None:
    value: Any = host
    for name in path:
        value = getattr(value, name, None)
        if value is None:
            return None
    return _visible(value)


def _first(*widgets: QWidget | None) -> QWidget | None:
    for widget in widgets:
        if widget is not None:
            return widget
    return None


def load_button(host: Any) -> QWidget | None:
    """Landing hero button when no game is loaded, header button otherwise."""
    if getattr(host, "current_game", None) is None:
        return _first(_widget(host, "btn_hero_load"), _widget(host, "btn_load"))
    return _first(_widget(host, "btn_load"), _widget(host, "btn_hero_load"))


def analyze_button(host: Any) -> QWidget | None:
    return _widget(host, "btn_analyze")


def board_panel(host: Any) -> QWidget | None:
    return _widget(host, "board_panel")


def move_list(host: Any) -> QWidget | None:
    return _widget(host, "move_list_panel")


def analysis_panel(host: Any) -> QWidget | None:
    return _widget(host, "analysis_panel")


def playback_controls(host: Any) -> QWidget | None:
    return _widget(host, "controls")


def explore_button(host: Any) -> QWidget | None:
    return _widget(host, "btn_explore")


def explorer_header(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "header_bar")


def explorer_board(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "board_widget")


def explorer_book_toggle(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "book_toggle")


def explorer_classify_toggle(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "chk_classify")


def explorer_board_tools(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "btn_flip")


def history_filters(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "filter_bar")


def history_games(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "game_list")


def history_import(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "btn_import")


def history_export(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "btn_export")


def metrics_dashboard(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "stacked_widget")


def metrics_refresh(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "btn_refresh")


def metrics_filters(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "filter_bar")


def metrics_stats(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "stats_container")


def metrics_charts(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "charts_container")


def drilldown_back(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "drill_down_view", "btn_back")


def drilldown_badge(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "drill_down_view", "badge_count")


def drilldown_positions(host: Any) -> QWidget | None:
    view = getattr(getattr(host, "metrics_view", None), "drill_down_view", None)
    if view is None:
        return None
    layout = getattr(view, "list_layout", None)
    if layout is not None and layout.count() > 0:
        item = layout.itemAt(0)
        card = item.widget() if item is not None else None
        if card is not None:
            return _visible(card)
    return _widget(host, "metrics_view", "drill_down_view", "list_container")


def drilldown_pagination(host: Any) -> QWidget | None:
    return _widget(host, "metrics_view", "drill_down_view", "pagination_bar")


def settings_categories(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "category_list")


def settings_search(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "search_input")


def settings_mode_toggle(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "mode_toggle_btn")


def settings_options(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "pages")


def settings_save(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "save_settings_btn")
