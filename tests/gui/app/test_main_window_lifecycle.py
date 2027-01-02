from unittest.mock import MagicMock

from PyQt6.QtWidgets import QApplication

from src.backend.storage.models import GameAnalysis, GameMetadata
from src.constants import PAGE_SETTINGS
from src.gui.main_window import MainWindow
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.theme.palette import DARK, LIGHT


def test_mainwindow_lifecycle_and_page_switch(qapp, qtbot, monkeypatch):
    """Test that MainWindow initializes with proper defaults and switches pages correctly."""
    window = MainWindow()
    qtbot.addWidget(window)
    assert window.windowTitle() == "Chess Analyzer Pro"
    # The hidden Explorer must not start a Stockfish search on launch.
    assert window.explorer_view.session.current_fen is None
    window.show()
    assert window.stack.currentIndex() == 0

    # Initial Hero Focus state (no game loaded)
    assert window.left_widget.isHidden()
    assert window.analysis_panel.isHidden()
    assert not window.welcome_panel.isHidden()
    assert not window.empty_state_cta.isHidden()
    assert window.btn_analyze.isHidden()
    assert window.board_widget.eval_bar.isHidden()
    assert window.left_widget.maximumWidth() == 420
    # Landing has no generic "Analysis View" header or duplicate Load button.
    assert window.analysis_header_bar.isHidden()
    assert not window.btn_actions.isVisible()
    assert not window.btn_hero_load.isHidden()
    assert not window.btn_hero_paste.isHidden()

    # showEvent defers the historic puzzle with a zero-delay timer; drain it
    # deterministically instead of polling with a timeout.
    QApplication.processEvents()
    assert window.historic_info_bar.isVisible()

    # Historic puzzle can be revealed directly from the landing bar.
    window._load_random_historic_position()
    assert window.btn_hib_reveal.isEnabled()
    assert not window.btn_hib_reveal.isHidden()
    assert window.btn_hib_explore.isHidden()
    window._reveal_historic_move()
    assert window._historic_move_found is True
    assert window.btn_hib_reveal.isHidden()
    assert not window.btn_hib_explore.isHidden()
    assert window._hib_celebration.isVisible()

    # The classic puzzle chrome is still painted per-widget, while the migrated
    # rich-text label follows the global tone stylesheet. A theme switch must
    # leave the label's semantic tone intact while the resolver moves with the
    # active palette.
    monkeypatch.setattr(ThemeManager, "apply_app_stylesheet", classmethod(lambda cls: None))
    previous_mode = ThemeManager.mode()
    try:
        ThemeManager.set_mode("dark")
        assert window._hib_cel_text.tone.value == "primary"
        assert Styles.get_tone_color(window._hib_cel_text.tone) == DARK.text_primary
        ThemeManager.set_mode("light")
        assert ThemeManager.palette().text_primary == LIGHT.text_primary
        assert Styles.get_tone_color(window._hib_cel_text.tone) == LIGHT.text_primary
        assert window._hib_hint.styleSheet() == ""
        assert window._hib_hint.property("tone") == "primary"
    finally:
        ThemeManager.set_mode(previous_mode)

    # Dragging a PGN highlights the hero card as the drop target.
    window.game_loading_controller._set_drop_highlight(True)
    assert window.lbl_hero_hint.text() == "Drop to load game"
    assert window.lbl_hero_keys.isHidden()
    window.game_loading_controller._set_drop_highlight(False)
    assert window.lbl_hero_hint.text() == window._hero_hint_default
    assert not window.lbl_hero_keys.isHidden()

    # The revealed position opens directly in the Explorer.
    revealed_fen = window.board_widget.board.fen()
    window._explore_historic_position()
    assert window.explorer_view.starting_fen == revealed_fen

    # switch_page defers the stack change with a zero-delay timer.
    QApplication.processEvents()
    assert window.stack.currentIndex() == 1

    # Trigger switch to page 1
    window.switch_page(1)
    QApplication.processEvents()
    assert window.stack.currentIndex() == 1

    # Guard ongoing analysis: clicking active game returns to page 0; other game is blocked
    mock_worker = MagicMock()
    mock_worker.isRunning.return_value = True
    window.analysis_controller.worker = mock_worker

    meta = GameMetadata(
        white="W", black="B", result="1-0", date="2024.01.01", event="E", headers={}
    )
    game_active = GameAnalysis(game_id="active_1", metadata=meta, moves=[])
    game_other = GameAnalysis(game_id="other_2", metadata=meta, moves=[])

    # Loading a game expands to 3-column analysis workspace
    window.game_loading_controller.load_game(game_active)
    assert not window.left_widget.isHidden()
    assert not window.analysis_panel.isHidden()
    assert not window.analysis_header_bar.isHidden()
    assert window.welcome_panel.isHidden()
    assert window.empty_state_cta.isHidden()
    assert not window.btn_analyze.isHidden()
    assert not window.board_widget.eval_bar.isHidden()

    window.game_loading_controller.load_game_from_history(game_active)
    QApplication.processEvents()
    assert window.stack.currentIndex() == 0
    assert window.btn_actions.isVisible()

    warning_called = []
    monkeypatch.setattr(
        window, "show_toast", lambda *args, **kwargs: warning_called.append(True)
    )
    window.game_loading_controller.load_game_from_history(game_other)
    assert len(warning_called) == 1
    assert window.current_game.game_id == "active_1"

    window.analysis_controller.worker = None
    # Settings and Metrics are built lazily on their first visit/access.
    assert window._settings_view is None
    assert window.metrics_view is None
    window._do_switch_page(PAGE_SETTINGS, user_initiated=False)
    assert window._settings_view is not None
    assert window.stack.widget(PAGE_SETTINGS) is window._settings_view
    assert window._settings_view.parent() is window.stack
    settings_view = window._settings_view
    window._do_switch_page(PAGE_SETTINGS, user_initiated=False)
    assert window._settings_view is settings_view
    assert window._ensure_metrics_view() is True
    assert window.metrics_view.parent() is window.stack
    assert window._ensure_metrics_view() is False

    classifier = MagicMock()
    window.explorer_view.classifier = classifier
    window.close()
    classifier.shutdown.assert_called()
