"""Behavioural checks for the redesigned Load Game dialog shell."""

import pytest
from PyQt6.QtCore import QDate

from src.constants import MAX_PGN_TEXT_CHARS
from src.gui.dialogs.load_game.helpers import format_display_date, game_row
from src.gui.dialogs.load_game.online_fetch_panel import (
    _STATE_ERROR,
    _STATE_FORM,
    _STATE_LOADING,
)
from src.gui.dialogs.load_game_dialog import LoadGameDialog


def test_game_row_formats_dates_and_metadata():
    assert format_display_date("2024-05-06") == "May 06, 2024"
    assert format_display_date("????.??.??") == "Unknown date"

    line1, line2 = game_row(
        date="2024-05-06",
        time_class="blitz",
        result="1-0",
        moves=42,
        white="Alice",
        black="Bob",
        white_elo=2100,
        black_elo=2000,
        opening="Sicilian Defense",
    )

    assert line1 == "May 06, 2024  ·  BLITZ  ·  1-0  ·  42 moves"
    assert line2 == "Alice (2100)  vs  Bob (2000)  ·  Sicilian Defense"

    line1, _ = game_row(
        date="2024-05-06",
        time_class="blitz",
        result="1-0",
        moves=None,
        white="Alice",
        black="Bob",
        white_elo=2100,
        black_elo=2000,
    )
    assert "moves" not in line1


def test_pgn_text_panel_rejects_oversized_text(dialog):
    panel = dialog._pgn_text_panel

    assert panel.load_initial_text("x" * (MAX_PGN_TEXT_CHARS + 1)) is False
    assert panel._text_edit.toPlainText() == ""


@pytest.fixture
def dialog(qtbot):
    dlg = LoadGameDialog()
    qtbot.addWidget(dlg)
    dlg.show()
    yield dlg
    dlg.close()


def test_shell_has_tabs_and_pgn_modes(dialog):
    panel = dialog._online_fetch_panel

    assert dialog.pages.count() == 2
    assert panel.date_picker.maximum() == QDate.currentDate()
    assert dialog.pgn_stack.count() == 2
    assert dialog.pgn_mode.value() == "file"


def test_scaled_load_game_overlay_fits_its_controls(qtbot, qapp):
    from PyQt6.QtCore import QPoint
    from PyQt6.QtWidgets import QWidget

    from src.gui.components import OverlayManager
    from src.gui.dialogs.load_game_dialog import open_load_game_overlay
    from src.gui.theme import ThemeManager

    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.55)
        host = QWidget()
        host.resize(1600, 1000)
        host.show()
        trigger = QWidget(host)
        qtbot.addWidget(host)

        open_load_game_overlay(trigger)
        qapp.processEvents()
        manager = OverlayManager.for_window(trigger)
        card = manager.top_card
        assert card is not None
        assert card.max_width == ThemeManager.scaled_px(680)
        online = card.content._online_fetch_panel
        assert online.form_card.width() == ThemeManager.scaled_px(520)
        for selector in (online.platform_selector, online.mode_selector):
            pos = selector.mapTo(card, QPoint(0, 0))
            assert pos.x() >= 0
            assert pos.x() + selector.width() <= card.width()

        ThemeManager.set_text_scale(1.0)
        qapp.processEvents()
        qapp.processEvents()
        assert card.max_width == 680
        assert online.form_card.width() == 520
        manager.close_top()
        qapp.processEvents()
    finally:
        ThemeManager.set_text_scale(previous_scale)


def test_switching_tabs_preserves_pgn_text(dialog):
    dialog.tabs.set_current_index(1)
    dialog.pgn_mode.set_value("text")
    dialog._on_pgn_mode_changed("text")
    dialog._pgn_text_panel._text_edit.setPlainText('[White "A"]\n\n1. e4 e5 *')

    dialog.tabs.set_current_index(0)
    dialog.tabs.set_current_index(1)

    assert "1. e4 e5" in dialog._pgn_text_panel._text_edit.toPlainText()


def test_switching_to_pgn_cancels_an_inflight_fetch(dialog):
    dialog.tabs.set_current_index(0)
    panel = dialog._online_fetch_panel

    class _FakeWorker:
        def __init__(self):
            self.cancelled = False

        def cancel(self):
            self.cancelled = True

    worker = _FakeWorker()
    panel._worker = worker
    panel.state_stack.setCurrentIndex(_STATE_LOADING)

    dialog.tabs.set_current_index(1)

    assert worker.cancelled is True
    assert panel._worker is None
    assert panel.state_stack.currentIndex() == _STATE_FORM


def test_mode_controls_visibility_and_button_copy(dialog):
    dialog.tabs.set_current_index(0)
    panel = dialog._online_fetch_panel

    panel.mode_selector.tabs.set_current_index(1)
    panel._on_mode_changed("date")
    assert panel.date_field.isVisible() is True
    assert panel.url_field.isVisible() is False
    assert panel.fetch_btn.text() == "Fetch games"

    panel.mode_selector.tabs.set_current_index(2)
    panel._on_mode_changed("url")
    assert panel.date_field.isVisible() is False
    assert panel.url_field.isVisible() is True
    assert panel.username_field.isVisible() is True
    assert panel.fetch_btn.text() == "Fetch game"

    panel.platform_selector.setValue("lichess")
    panel._on_platform_changed("lichess")
    assert panel.username_field.isVisible() is False


def test_url_platform_detection(dialog):
    panel = dialog._online_fetch_panel

    assert panel._platform_for_url("https://lichess.org/abcd1234") == "lichess"
    assert panel._platform_for_url("https://www.chess.com/game/live/123") == "chesscom"
    assert panel._platform_for_url("https://example.com/game") is None


def test_chesscom_url_fetch_requires_a_username(dialog, monkeypatch):
    panel = dialog._online_fetch_panel
    panel.mode_selector.setValue("url")
    panel._on_mode_changed("url")
    panel.username_input.setText("")
    panel.url_input.setText("https://www.chess.com/game/live/123456")

    warnings = []
    monkeypatch.setattr(
        "src.gui.dialogs.load_game.online_fetch_panel.ToastManager.warning",
        lambda *args, **kwargs: warnings.append(args),
    )

    panel._fetch()

    assert warnings
    assert panel._worker is None
    assert panel.state_stack.currentIndex() == _STATE_FORM


def test_empty_and_error_states_have_recovery_paths(dialog):
    panel = dialog._online_fetch_panel

    panel._show_state(_STATE_ERROR)
    panel._error_message.setText("offline")
    panel._show_filters()
    assert panel.state_stack.currentIndex() == _STATE_FORM

    panel._show_state(3)
    assert panel._empty_icon.pixmap().isNull() is False
