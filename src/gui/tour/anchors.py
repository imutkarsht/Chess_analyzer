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


def _active_load_panel(host: Any) -> QWidget | None:
    overlay_manager = getattr(host, "_overlay_manager", None)
    top_card = getattr(overlay_manager, "top_card", None) if overlay_manager else None
    if top_card is None or sip.isdeleted(top_card):
        return None
    from src.gui.dialogs.load_game_dialog import LoadGamePanel

    return top_card.findChild(LoadGamePanel)


def _import_view_widget(host: Any, attr: str) -> QWidget | None:
    hv = getattr(host, "history_view", None)
    if hv is None:
        return None
    page_stack = getattr(hv, "page_stack", None)
    import_view = getattr(hv, "import_view", None)
    if page_stack is not None and page_stack.currentWidget() is not import_view:
        return None
    return _widget(import_view, attr)


def landing_cta(host: Any) -> QWidget | None:
    return _first(_widget(host, "empty_state_cta"), _load_button(host))


def load_panel_tabs(host: Any) -> QWidget | None:
    return _widget(_active_load_panel(host), "tabs")


def load_online_form(host: Any) -> QWidget | None:
    panel = _active_load_panel(host)
    fetch = getattr(panel, "_online_fetch_panel", None) if panel is not None else None
    if fetch is None:
        return None
    state_stack = getattr(fetch, "state_stack", None)
    if state_stack is not None and state_stack.currentIndex() == 0:
        return _first(_visible(getattr(fetch, "form_card", None)), _visible(state_stack))
    return _visible(state_stack)


def import_table(host: Any) -> QWidget | None:
    return _import_view_widget(host, "table")


def import_actions(host: Any) -> QWidget | None:
    return _import_view_widget(host, "action_bar")


def engine_lines(host: Any) -> QWidget | None:
    return _first(
        _widget(host, "analysis_panel", "evaluation_tab", "lines_widget"),
        move_list(host),
    )


def analysis_tabs(host: Any) -> QWidget | None:
    return _widget(host, "analysis_panel", "tabs")


def variation_entry(host: Any) -> QWidget | None:
    return _first(_widget(host, "variation_graph"), engine_lines(host))


def settings_display(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "display_settings")


def settings_board_pieces(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "board_pieces_settings")


def settings_book(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "book_settings")


def settings_analysis_presets(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "analysis_preset_settings")


def settings_appearance(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "theme_accent_settings")


def settings_window_layout(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "window_layout_settings")


def settings_guided_tours(host: Any) -> QWidget | None:
    return _widget(host, "settings_view", "tour_settings")


def _load_button(host: Any) -> QWidget | None:
    """Landing hero button when no game is loaded, header button otherwise."""
    if getattr(host, "current_game", None) is None:
        return _first(_widget(host, "btn_hero_load"), _widget(host, "btn_actions"))
    return _first(_widget(host, "btn_actions"), _widget(host, "btn_hero_load"))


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
    return _widget(host, "btn_actions") or _widget(host, "btn_explore")


def explorer_header(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "header_bar")


def explorer_board(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "board_widget")


def explorer_book_source(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "book_source_control")


def explorer_book_toggle(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "book_toggle")


def explorer_classify_toggle(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "chk_classify")


def explorer_board_tools(host: Any) -> QWidget | None:
    return _widget(host, "explorer_view", "btn_flip")


def history_filters(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "filter_bar")


def journey_history_filters(host: Any) -> QWidget | None:
    hv = getattr(host, "history_view", None)
    if hv is None or not getattr(hv, "games", None):
        return None
    return history_filters(host)


def history_first_game(host: Any) -> QWidget | None:
    gl = _widget(host, "history_view", "game_list")
    if gl is None:
        return None
    hv = getattr(host, "history_view", None)
    if hv is not None and not getattr(hv, "games", None):
        return None
    lw = getattr(gl, "list_widget", None)
    if lw is not None and lw.count() > 0:
        item = lw.item(0)
        widget = lw.itemWidget(item) if item is not None else None
        if widget is not None and _visible(widget) is not None:
            return widget
    return gl


def history_import(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "btn_import")


def history_batch(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "btn_batch")


def history_export(host: Any) -> QWidget | None:
    return _widget(host, "history_view", "btn_export")


def metrics_dashboard(host: Any) -> QWidget | None:
    if metrics_stats(host) is None:
        return None
    return _first(
        _widget(host, "metrics_view", "lbl_games_badge"),
        _widget(host, "metrics_view", "header_bar"),
    )


def metrics_ready_stats(host: Any) -> QWidget | None:
    cfg = getattr(host, "config_manager", None)
    if cfg is None or not (
        getattr(cfg, "chesscom_username", "")
        or getattr(cfg, "lichess_username", "")
    ):
        return None
    return metrics_dashboard(host)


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


def play_hub(host: Any) -> QWidget | None:
    return _widget(host, "_play_view", "hub")
