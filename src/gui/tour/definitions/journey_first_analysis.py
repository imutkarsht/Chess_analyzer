# SPDX-License-Identifier: GPL-3.0-only
"""First-analysis interactive onboarding journey."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import FIRST_ANALYSIS_JOURNEY_ID, Tour, TourStep
from src.constants import (
    APP_VERSION,
    PAGE_ANALYSIS,
    PAGE_EXPLORER,
    PAGE_HISTORY,
    PAGE_METRICS,
    PAGE_SETTINGS,
    SRC_CHESSCOM,
)
from src.gui.tour import anchors
from src.i18n import tr


def _switch_page(host: Any, page_index: int) -> None:
    if hasattr(host, "stack") and host.stack.currentIndex() != page_index:
        if hasattr(host, "sidebar"):
            host.sidebar.set_active(page_index)
        if hasattr(host, "_do_switch_page"):
            host._do_switch_page(page_index, user_initiated=False)


def _open_load_dialog(host: Any) -> None:
    if anchors.load_panel_tabs(host) is not None:
        return
    controller = getattr(host, "game_loading_controller", None)
    if controller is not None:
        controller.open_load_dialog(SRC_CHESSCOM)


def _ensure_load_online(host: Any) -> None:
    _open_load_dialog(host)
    panel = anchors._active_load_panel(host)
    if panel is not None and hasattr(panel, "tabs") and panel.tabs.current_index() != 0:
        panel.switch_source(SRC_CHESSCOM)


def _trigger_fetch(host: Any) -> None:
    panel = anchors._active_load_panel(host)
    fetch = getattr(panel, "_online_fetch_panel", None) if panel is not None else None
    if fetch is None:
        return
    state_stack = getattr(fetch, "state_stack", None)
    if state_stack is not None and state_stack.currentIndex() != 0:
        fetch._show_filters()
        return
    fetch._fetch()


def _history_open_target(host: Any):
    if getattr(host, "current_game", None) is not None:
        return None
    hv = getattr(host, "history_view", None)
    if hv is None or not getattr(hv, "games", []):
        return None
    return anchors.history_first_game(host)


def _open_first_history_game(host: Any) -> None:
    hv = getattr(host, "history_view", None)
    games = getattr(hv, "games", []) if hv is not None else []
    if hv is not None and games:
        hv.on_game_selected(games[0])


def _save_or_open_imported(host: Any) -> None:
    hv = getattr(host, "history_view", None)
    iv = getattr(hv, "import_view", None) if hv is not None else None
    if iv is None:
        return
    if iv.model.checked_count() > 0:
        iv._add_selected()
        return
    first = iv.model.candidate_at(0)
    if first is None:
        return
    if first.in_history:
        iv._emit_open(first)
        return
    iv.model.set_checked(first.candidate_id, True)
    iv._add_selected()


def _prepare_history_open(host: Any) -> None:
    if getattr(host, "current_game", None) is not None:
        return
    hv = getattr(host, "history_view", None)
    if hv is None or not getattr(hv, "games", []):
        return
    _switch_page(host, PAGE_HISTORY)
    if hasattr(hv, "close_import_workspace"):
        hv.close_import_workspace()
    if hasattr(hv, "load_history"):
        hv.load_history()


def _prepare_analysis_eval(host: Any) -> None:
    _switch_page(host, PAGE_ANALYSIS)
    panel = getattr(host, "analysis_panel", None)
    if panel is not None and hasattr(panel, "tabs"):
        panel.tabs.set_current_index(0)


def _start_analysis(host: Any) -> None:
    controller = getattr(host, "analysis_controller", None)
    if controller is not None and getattr(host, "current_game", None) is not None:
        controller.start_analysis()


def _trigger_explore_from_here(host: Any) -> None:
    if getattr(host, "current_game", None) is not None and hasattr(
        host, "explore_current_position"
    ):
        host.explore_current_position()
    if (
        hasattr(host, "stack")
        and host.stack.currentIndex() != PAGE_EXPLORER
        and hasattr(host, "_do_switch_page")
    ):
        if hasattr(host, "sidebar"):
            host.sidebar.set_active(PAGE_EXPLORER)
        host._do_switch_page(PAGE_EXPLORER, user_initiated=False)


def _prepare_explorer_handoff(host: Any) -> None:
    if hasattr(host, "stack") and host.stack.currentIndex() == PAGE_EXPLORER:
        return
    if getattr(host, "current_game", None) is not None:
        _trigger_explore_from_here(host)
        return
    _switch_page(host, PAGE_EXPLORER)


TOUR = Tour(
    id=FIRST_ANALYSIS_JOURNEY_ID,
    version=1,
    kind="journey",
    title=lambda: tr("tour.journey.first_analysis.title"),
    steps=(
        TourStep(
            id="journey.welcome",
            title=lambda: tr("tour.journey.welcome.title"),
            body=lambda: tr("tour.journey.welcome.body"),
            since=APP_VERSION,
        ),
        TourStep(
            id="journey.load_entry",
            title=lambda: tr("tour.journey.load_entry.title"),
            body=lambda: tr("tour.journey.load_entry.body"),
            since=APP_VERSION,
            target=anchors.landing_cta,
            prepare=lambda host: _switch_page(host, PAGE_ANALYSIS),
            interactive=True,
            action_label=lambda: tr("tour.journey.load_entry.action"),
            action=_open_load_dialog,
            require_action=True,
        ),
        TourStep(
            id="journey.load_overview",
            title=lambda: tr("tour.journey.load_overview.title"),
            body=lambda: tr("tour.journey.load_overview.body"),
            since=APP_VERSION,
            target=anchors.load_panel_tabs,
            prepare=_ensure_load_online,
            interactive=True,
        ),
        TourStep(
            id="journey.fetch_online",
            title=lambda: tr("tour.journey.fetch_online.title"),
            body=lambda: tr("tour.journey.fetch_online.body"),
            since=APP_VERSION,
            target=anchors.load_online_form,
            prepare=_ensure_load_online,
            interactive=True,
            action_label=lambda: tr("tour.journey.fetch_online.action"),
            action=_trigger_fetch,
            require_action=True,
        ),
        TourStep(
            id="journey.import_pick",
            title=lambda: tr("tour.journey.import_pick.title"),
            body=lambda: tr("tour.journey.import_pick.body"),
            since=APP_VERSION,
            target=anchors.import_table,
            prepare=lambda host: _switch_page(host, PAGE_HISTORY),
            interactive=True,
        ),
        TourStep(
            id="journey.import_actions",
            title=lambda: tr("tour.journey.import_actions.title"),
            body=lambda: tr("tour.journey.import_actions.body"),
            since=APP_VERSION,
            target=anchors.import_actions,
            prepare=lambda host: _switch_page(host, PAGE_HISTORY),
            interactive=True,
            action_label=lambda: tr("tour.journey.import_actions.action"),
            action=_save_or_open_imported,
            require_action=True,
        ),
        TourStep(
            id="journey.history_open",
            title=lambda: tr("tour.journey.history_open.title"),
            body=lambda: tr("tour.journey.history_open.body"),
            since=APP_VERSION,
            target=_history_open_target,
            prepare=_prepare_history_open,
            interactive=True,
            action_label=lambda: tr("tour.journey.history_open.action"),
            action=_open_first_history_game,
            require_action=True,
        ),
        TourStep(
            id="journey.analyze_game",
            title=lambda: tr("tour.journey.analyze_game.title"),
            body=lambda: tr("tour.journey.analyze_game.body"),
            since=APP_VERSION,
            target=anchors.analyze_button,
            prepare=lambda host: _switch_page(host, PAGE_ANALYSIS),
            interactive=True,
            action_label=lambda: tr("tour.journey.analyze_game.action"),
            action=_start_analysis,
            require_action=True,
        ),
        TourStep(
            id="journey.engine_lines",
            title=lambda: tr("tour.journey.engine_lines.title"),
            body=lambda: tr("tour.journey.engine_lines.body"),
            since=APP_VERSION,
            target=anchors.engine_lines,
            prepare=_prepare_analysis_eval,
        ),
        TourStep(
            id="journey.analysis_tabs",
            title=lambda: tr("tour.journey.analysis_tabs.title"),
            body=lambda: tr("tour.journey.analysis_tabs.body"),
            since=APP_VERSION,
            target=anchors.analysis_tabs,
        ),
        TourStep(
            id="journey.variations",
            title=lambda: tr("tour.journey.variations.title"),
            body=lambda: tr("tour.journey.variations.body"),
            since=APP_VERSION,
            target=anchors.variation_entry,
            prepare=_prepare_analysis_eval,
        ),
        TourStep(
            id="journey.explore_from_here",
            title=lambda: tr("tour.journey.explore_from_here.title"),
            body=lambda: tr("tour.journey.explore_from_here.body"),
            since=APP_VERSION,
            target=anchors.explore_button,
            prepare=lambda host: _switch_page(host, PAGE_ANALYSIS),
            interactive=True,
            action_label=lambda: tr("tour.journey.explore_from_here.action"),
            action=_trigger_explore_from_here,
            require_action=True,
        ),
        TourStep(
            id="journey.handoff_explore",
            title=lambda: tr("tour.journey.handoff_explore.title"),
            body=lambda: tr("tour.journey.handoff_explore.body"),
            since=APP_VERSION,
            target=anchors.explorer_board,
            prepare=_prepare_explorer_handoff,
        ),
        TourStep(
            id="journey.handoff_history",
            title=lambda: tr("tour.journey.handoff_history.title"),
            body=lambda: tr("tour.journey.handoff_history.body"),
            since=APP_VERSION,
            target=anchors.journey_history_filters,
            prepare=lambda host: (
                _switch_page(host, PAGE_HISTORY)
                if getattr(getattr(host, "history_view", None), "games", None)
                else None
            ),
        ),
        TourStep(
            id="journey.handoff_stats",
            title=lambda: tr("tour.journey.handoff_stats.title"),
            body=lambda: tr("tour.journey.handoff_stats.body"),
            since=APP_VERSION,
            target=anchors.metrics_ready_stats,
            prepare=lambda host: (
                _switch_page(host, PAGE_METRICS)
                if (
                    getattr(host, "config_manager", None) is not None
                    and (
                        getattr(host.config_manager, "chesscom_username", "")
                        or getattr(host.config_manager, "lichess_username", "")
                    )
                )
                else None
            ),
        ),
        TourStep(
            id="journey.handoff_settings",
            title=lambda: tr("tour.journey.handoff_settings.title"),
            body=lambda: tr("tour.journey.handoff_settings.body"),
            since=APP_VERSION,
            target=anchors.settings_categories,
            prepare=lambda host: _switch_page(host, PAGE_SETTINGS),
        ),
    ),
)
