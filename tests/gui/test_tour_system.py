# SPDX-License-Identifier: GPL-3.0-only
"""MainWindow tour integration, Settings replay card, Ctrl+T, and overlay pause."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QApplication, QDialog

from src.config.tour.defaults import default_tour_state
from src.config.tour.registry import FIRST_ANALYSIS_JOURNEY_ID, WHATS_NEW_TOUR_ID
from src.constants import (
    APP_VERSION,
    PAGE_ANALYSIS,
    PAGE_EXPLORER,
    PAGE_HISTORY,
    PAGE_METRICS,
    PAGE_SETTINGS,
)
from src.gui.components import OverlayCard, OverlayManager
from src.gui.tour import anchors
from src.utils.config import ConfigManager


@pytest.fixture(scope="module")
def shared_tour_window(qapp, tmp_path_factory):
    """One MainWindow for the module with isolated config/DB state."""
    data_dir = str(tmp_path_factory.mktemp("tour_window_data"))
    with pytest.MonkeyPatch.context() as mp:
        for module in (
            "src.utils.config",
            "src.backend.storage.game_history",
            "src.backend.storage.cache",
        ):
            mp.setattr(f"{module}.get_user_data_dir", lambda: data_dir)
        mp.setattr(ConfigManager, "_shared_config", None)

        from src.gui.main_window import MainWindow

        win = MainWindow()
        win.resize(1280, 800)
        win.show()
        qapp.processEvents()
        yield win
        win.close()


@pytest.fixture
def tour_window(shared_tour_window, qapp, enable_tour_autostart):
    win = shared_tour_window
    win._cancel_pending_autostart()
    if win.tour_manager.active:
        win.tour_manager.stop_silently()
    win.tour_manager._pending.clear()
    win.tour_manager._state = win.tour_manager._state.__class__()
    win.config_manager.set_tours(default_tour_state())
    win._tour_paused_by_overlay = False
    win._do_switch_page(PAGE_EXPLORER, user_initiated=False)
    qapp.processEvents()
    return win


def test_guided_tours_settings_card_lists_pages_and_emits_replay(qapp, qtbot) -> None:
    from src.gui.views.settings.tour_settings import TourSettings

    card = TourSettings()
    qtbot.addWidget(card)

    assert card.selected_tour_id() == WHATS_NEW_TOUR_ID
    tour_ids = [card.tour_combo.itemData(i) for i in range(card.tour_combo.count())]
    assert "page.analyze" in tour_ids
    assert "page.explore" in tour_ids
    assert "page.settings" in tour_ids

    emitted: list[str] = []
    card.replay_requested.connect(emitted.append)
    idx = card.tour_combo.findData("page.settings")
    card.tour_combo.setCurrentIndex(idx)
    card.replay_btn.click()

    assert emitted == ["page.settings"]


def test_autostart_requires_sidebar_navigation_and_allows_unseen_pages(
    tour_window, qapp
) -> None:
    win = tour_window

    # Programmatic navigation does not schedule auto-start.
    win._do_switch_page(PAGE_SETTINGS, user_initiated=False)
    assert win._pending_autostart is None

    # Empty History is not ready, so auto-start does not run or mark completed.
    win.history_view.games = []
    win._do_switch_page(PAGE_HISTORY, user_initiated=True)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False
    assert "page.history" not in win.tour_manager.state.completed

    # Sidebar navigation to Settings starts its page tour.
    win._do_switch_page(PAGE_SETTINGS, user_initiated=True)
    assert win._pending_autostart == (PAGE_SETTINGS, False, False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == "page.settings"

    # Skipping persists dismissal and blocks revisiting Settings, while unseen
    # ready pages can still auto-start in the same session.
    win.tour_manager.skip()
    assert win.config_manager.tours["dismissed"]["page.settings"] == 1

    win._do_switch_page(PAGE_SETTINGS, user_initiated=True)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False

    win._do_switch_page(PAGE_EXPLORER, user_initiated=True)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == "page.explore"
    win.tour_manager.finish()


def test_autostart_blocked_when_hidden_modal_or_overlay_open(
    tour_window, monkeypatch
) -> None:
    win = tour_window
    win._do_switch_page(PAGE_SETTINGS, user_initiated=True)

    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: QDialog()))
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False

    monkeypatch.setattr(QApplication, "activeModalWidget", staticmethod(lambda: None))
    om = OverlayManager.for_window(win)
    card = OverlayCard(title="Blocking overlay")
    om.open(card)
    try:
        win._do_switch_page(PAGE_SETTINGS, user_initiated=True)
        win._on_tour_autostart_timeout()
        assert win.tour_manager.active is False
    finally:
        om.close_top()
        QApplication.processEvents()


def test_overlay_stack_pauses_and_resumes_active_tour(tour_window, qapp) -> None:
    win = tour_window
    assert win.replay_tour("page.settings") is True
    assert win.tour_manager.active is True
    assert win.tour_overlay.isVisible()

    om = OverlayManager.for_window(win)
    events: list[bool] = []
    om.stack_changed.connect(events.append)

    card = OverlayCard(title="Load Game")
    om.open(card)
    assert events[-1] is True
    assert win.tour_manager.paused is True
    assert not win.tour_overlay.isVisible()

    om.close_top()
    qapp.processEvents()
    assert events[-1] is False
    assert win.tour_manager.paused is False
    assert win.tour_overlay.isVisible()


def test_ctrl_t_drilldown_and_replay_queueing(tour_window, qapp) -> None:
    win = tour_window

    # Ctrl+T / start_tour starts the current page tour.
    win._do_switch_page(PAGE_EXPLORER, user_initiated=False)
    assert win.start_tour() is True
    assert win.tour_manager.current_tour.id == "page.explore"

    # Replaying another tour while active queues it instead of stacking.
    assert win.replay_tour("page.settings") is False
    assert win.tour_manager.current_tour.id == "page.explore"
    assert win.tour_manager.pending == ("page.settings",)

    win.tour_manager.finish()
    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == "page.settings"
    assert win.stack.currentIndex() == PAGE_SETTINGS
    win.tour_manager.finish()

    # On Metrics drill-down, start_tour chooses the drill-down tour.
    win._ensure_metrics_view()
    win._do_switch_page(PAGE_METRICS, user_initiated=False)
    win.metrics_view.stacked_widget.setCurrentIndex(1)
    qapp.processEvents()
    assert win.start_tour() is True
    assert win.tour_manager.current_tour.id == "page.metrics_drilldown"


def test_close_shutdown_persists_active_tour_dismissal(tour_window) -> None:
    win = tour_window
    assert win.replay_tour("page.explore") is True
    assert win.tour_manager.active is True

    win._shutdown_tour()
    assert win.tour_manager.active is False
    assert win.config_manager.tours["dismissed"]["page.explore"] == 1


def test_whats_new_upgrade_triggers_on_launch_and_restores_origin_page(
    tour_window, qapp
) -> None:
    win = tour_window
    win.tour_manager._state.last_seen_app_version = "2.6.0"
    win._do_switch_page(PAGE_EXPLORER, user_initiated=False)
    qapp.processEvents()

    win._schedule_tour_autostart(PAGE_EXPLORER, initial_launch=True)
    win._on_tour_autostart_timeout()

    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == WHATS_NEW_TOUR_ID
    assert win.tour_manager.next() is True
    assert win.stack.currentIndex() == PAGE_SETTINGS

    win.tour_manager.finish()
    assert win.stack.currentIndex() == PAGE_EXPLORER
    assert win.tour_manager.state.last_seen_app_version == APP_VERSION


def test_first_analysis_journey_handles_load_overlay_fetch_states_and_analysis(
    tour_window, qapp, sample_game
) -> None:
    win = tour_window
    win.current_game = None
    win._do_switch_page(PAGE_ANALYSIS, user_initiated=False)
    qapp.processEvents()

    win._schedule_tour_autostart(PAGE_ANALYSIS, initial_launch=True)
    win._on_tour_autostart_timeout()

    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == FIRST_ANALYSIS_JOURNEY_ID
    assert win.tour_manager.state.last_seen_app_version == APP_VERSION

    # Step 2: Landing Load/Paste CTA -> opening Load Game moves into popup steps.
    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.load_entry"
    assert win.tour_overlay.bubble.cta_btn.isVisible() is True
    assert win.tour_overlay.bubble.next_btn.isVisible() is False
    assert (
        win.tour_overlay.bubble.back_btn.sizeHint().width()
        <= win.tour_overlay.bubble.back_btn.width()
    )

    win.game_loading_controller.open_load_dialog(0)
    qapp.processEvents()
    assert win.tour_manager.active is True
    assert win.tour_manager.paused is False
    assert win.tour_manager.current_step.id == "journey.load_overview"

    # Step 4: Online fetch gates Next behind Fetch and handles empty username/results.
    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.fetch_online"
    assert win.tour_overlay.bubble.next_btn.isVisible() is False
    assert win.tour_overlay.bubble.cta_btn.text() == "Fetch games"
    panel = anchors._active_load_panel(win)
    assert panel is not None
    fetch = panel._online_fetch_panel
    fetch.username_input.clear()
    win.tour_overlay.bubble.cta_btn.click()
    assert "Username needed" in win.tour_overlay.bubble.title_label.text()

    fetch.fetch_empty.emit()
    assert "No games found" in win.tour_overlay.bubble.title_label.text()

    # Cancelling Load Game returns cleanly to landing entry step.
    OverlayManager.for_window(win).close_top()
    qapp.processEvents()
    assert win.tour_manager.current_step.id == "journey.load_entry"

    # Loading a game advances to Analyze; running analysis pauses and resumes.
    win.current_game = sample_game
    win.game_loading_controller._update_analysis_view_mode(has_game=True)
    win.game_loading_controller.game_loaded.emit(sample_game)
    assert win.tour_manager.current_step.id == "journey.analyze_game"

    win.analysis_controller.analysis_started.emit()
    assert win.tour_manager.paused is True
    assert not win.tour_overlay.isVisible()

    win.analysis_controller.analysis_completed.emit(sample_game)
    assert win.tour_manager.paused is False
    assert win.tour_manager.current_step.id == "journey.engine_lines"

    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.analysis_tabs"

    # Variations point to engine lines (not board), and then Explore from here hands off to Explorer.
    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.variations"
    assert anchors.variation_entry(win) is win.analysis_panel.evaluation_tab.lines_widget

    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.explore_from_here"
    assert win.tour_overlay.bubble.next_btn.isVisible() is False
    assert win.tour_overlay.bubble.cta_btn.text() == "Explore from here"
    win.tour_overlay.bubble.cta_btn.click()
    qapp.processEvents()
    assert win.stack.currentIndex() == PAGE_EXPLORER
    assert win.explorer_view.chk_engine.isChecked() is True
    assert win.explorer_view.lines_widget.isVisible() is True
    assert win.tour_manager.current_step.id == "journey.handoff_explore"

    # Handoff finishes through Settings (History/Stats skipped here when unpopulated).
    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.handoff_settings"

    win.tour_manager.skip()
    assert win.config_manager.tours["dismissed"][FIRST_ANALYSIS_JOURNEY_ID] == 1


def test_first_analysis_journey_multi_game_import_transitions_to_history(
    tour_window, qapp, sample_pgn_chesscom, sample_game
) -> None:
    from src.backend.models.import_candidates import GameBatch, GameCandidate

    win = tour_window
    win.current_game = None
    win._do_switch_page(PAGE_ANALYSIS, user_initiated=False)
    qapp.processEvents()

    assert win.tour_manager.start_tour(FIRST_ANALYSIS_JOURNEY_ID, force=True) is True
    win.game_loading_controller.open_load_dialog(0)
    qapp.processEvents()
    assert win.tour_manager.jump_to("journey.fetch_online") is True

    panel = anchors._active_load_panel(win)
    assert panel is not None
    batch = GameBatch(
        label="Chess.com · tester",
        candidates=[
            GameCandidate(
                candidate_id=1,
                source="chesscom",
                white="W1",
                black="B1",
                date="2024.01.01",
                result="1-0",
                time_class="blitz",
                event="Live",
                opening="Ruy Lopez",
                white_elo="1500",
                black_elo="1400",
                move_count=14,
                pgn=sample_pgn_chesscom,
            ),
            GameCandidate(
                candidate_id=2,
                source="chesscom",
                white="W2",
                black="B2",
                date="2024.01.02",
                result="0-1",
                time_class="rapid",
                event="Live",
                opening="Sicilian",
                white_elo="1510",
                black_elo="1490",
                move_count=20,
                pgn=sample_pgn_chesscom,
            ),
        ],
    )
    panel._online_fetch_panel.batch_ready.emit(batch)
    qapp.processEvents()

    assert win.stack.currentIndex() == PAGE_HISTORY
    assert win.tour_manager.active is True
    assert win.tour_manager.current_step.id == "journey.import_pick"

    assert win.tour_manager.next() is True
    assert win.tour_manager.current_step.id == "journey.import_actions"
    assert win.tour_overlay.bubble.next_btn.isVisible() is False
    assert win.tour_overlay.bubble.cta_btn.text() == "Save to History"

    # Simulate Add selected completing (with saved game in history).
    win.history_manager.save_game(sample_game, sample_game.pgn_content)
    win.history_view.import_view.games_added.emit(1, 0)
    assert win.tour_manager.active is True
    assert win.tour_manager.current_step.id == "journey.history_open"
    assert win.tour_overlay.bubble.next_btn.isVisible() is False
    assert win.tour_overlay.bubble.cta_btn.text() == "Open top game"

    win.tour_overlay.bubble.cta_btn.click()
    assert win.tour_manager.current_step.id == "journey.analyze_game"


def test_conditional_targeting_for_metrics_and_history_steps(
    tour_window, qapp, sample_game
) -> None:
    win = tour_window
    win.config_manager.set("chesscom_username", "")
    win.config_manager.set("lichess_username", "")
    win._ensure_metrics_view()
    win._do_switch_page(PAGE_METRICS, user_initiated=False)
    qapp.processEvents()

    # Empty Metrics (Setup Required) never triggers the Metrics tour or handoff.
    win._schedule_tour_autostart(PAGE_METRICS, initial_launch=False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False
    assert anchors.metrics_ready_stats(win) is None
    assert "page.metrics" not in win.tour_manager.state.completed

    # Once usernames are configured and the dashboard finishes loading asynchronously,
    # dashboard_ready schedules and starts the Stats tour and marks it complete.
    win.config_manager.set("chesscom_username", "tester")
    win.metrics_view.usernames = ["tester"]
    win.metrics_view.on_stats_ready(
        {
            "total": 1,
            "wins": 1,
            "draws": 0,
            "losses": 0,
            "win_rate": 100.0,
            "avg_accuracy": 90.0,
            "clean_games": 1,
            "clean_games_pct": 100.0,
            "quality_counts": {},
            "detailed_quality_counts": {},
            "filter_applied": {
                "format": "All Formats",
                "date": "All Time",
                "color": "All Colors",
            },
        }
    )
    qapp.processEvents()
    assert win._pending_autostart == (PAGE_METRICS, False, False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == "page.metrics"
    while win.tour_manager.next():
        pass
    assert win.tour_manager.state.completed["page.metrics"] == 1

    # History with 1 analyzed game skips hidden batch step until 2 unanalyzed appear.
    analyzed = sample_game
    analyzed.analysis = {"moves": [{"eval": 0}]}
    win.history_manager.save_game(analyzed, analyzed.pgn_content)
    win._do_switch_page(PAGE_HISTORY, user_initiated=False)
    win.history_view.load_history()
    qapp.processEvents()

    shown: list[str] = []
    win.tour_manager.step_changed.connect(
        lambda _t, step, _i, _n: shown.append(step.id)
    )
    assert win.history_view.btn_batch.isVisible() is False
    win._schedule_tour_autostart(PAGE_HISTORY, initial_launch=False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    while win.tour_manager.next():
        pass
    assert "page.history.batch" not in shown
    assert len(shown) == 4
    assert "page.history" not in win.tour_manager.state.completed

    # Simulate >= 2 unanalyzed games making Batch Analyze visible via history_loaded.
    shown.clear()
    win.history_view.btn_batch.setVisible(True)
    win.history_view.history_loaded.emit()
    assert win._pending_autostart == (PAGE_HISTORY, False, False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    assert shown == ["page.history.batch"]
    win.tour_manager.finish()
    assert win.tour_manager.state.completed["page.history"] == 1
