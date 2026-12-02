# SPDX-License-Identifier: GPL-3.0-only
"""MainWindow tour integration, Settings replay card, Ctrl+T, and overlay pause."""

from __future__ import annotations

import pytest
from PyQt6.QtWidgets import QApplication, QDialog

from src.config.tour.defaults import default_tour_state
from src.constants import PAGE_EXPLORER, PAGE_HISTORY, PAGE_METRICS, PAGE_SETTINGS
from src.gui.components import OverlayCard, OverlayManager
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
    win._tour_autostarted_this_launch = False
    win._tour_paused_by_overlay = False
    win._do_switch_page(PAGE_EXPLORER, user_initiated=False)
    qapp.processEvents()
    return win


def test_guided_tours_settings_card_lists_pages_and_emits_replay(qapp, qtbot) -> None:
    from src.gui.views.settings.tour_settings import TourSettings

    card = TourSettings()
    qtbot.addWidget(card)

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


def test_autostart_requires_sidebar_navigation_and_limits_one_per_launch(
    tour_window, qapp
) -> None:
    win = tour_window

    # Programmatic navigation does not schedule auto-start.
    win._do_switch_page(PAGE_SETTINGS, user_initiated=False)
    assert win._pending_autostart is None

    # Empty History is not ready, so auto-start does not run or consume launch slot.
    win.history_view.games = []
    win._do_switch_page(PAGE_HISTORY, user_initiated=True)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False
    assert win._tour_autostarted_this_launch is False

    # Sidebar navigation to Settings starts once and consumes the launch slot.
    win._do_switch_page(PAGE_SETTINGS, user_initiated=True)
    assert win._pending_autostart == (PAGE_SETTINGS, False)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is True
    assert win.tour_manager.current_tour.id == "page.settings"
    assert win._tour_autostarted_this_launch is True

    # Skipping persists dismissal and blocks a second auto-start this launch.
    win.tour_manager.skip()
    assert win.config_manager.tours["dismissed"]["page.settings"] == 1

    win._do_switch_page(PAGE_EXPLORER, user_initiated=True)
    win._on_tour_autostart_timeout()
    assert win.tour_manager.active is False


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


def test_close_shutdown_persists_active_tour_dismissal(
    tour_window, tmp_path, monkeypatch
) -> None:
    win = tour_window
    assert win.replay_tour("page.explore") is True
    assert win.tour_manager.active is True

    win._shutdown_tour()
    assert win.tour_manager.active is False
    assert win.config_manager.tours["dismissed"]["page.explore"] == 1
