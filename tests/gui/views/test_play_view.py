# SPDX-License-Identifier: GPL-3.0-only
"""GUI tests for Play & Learn Hub, Setup, ClockController, and PlayView."""

from __future__ import annotations

import chess

from src.backend.play import ClockConfig, GameSetup, PositionSource, preset_by_id
from src.gui.views.play import ClockController, PlayView, format_clock_ms


def test_format_clock_ms():
    assert format_clock_ms(None) == "∞"
    assert format_clock_ms(300_000) == "05:00"
    assert format_clock_ms(12_100) == "00:13"
    assert format_clock_ms(5_400) == "5.4"
    assert format_clock_ms(0) == "0.0"


def test_clock_controller_ticks_awards_increment_and_flags(qapp):
    now = [100.0]
    flagged: list[chess.Color] = []
    clock = ClockController(clock_fn=lambda: now[0])
    clock.flagged.connect(flagged.append)
    clock.configure(ClockConfig(initial_seconds=10, increment_seconds=2))

    clock.start_turn(chess.WHITE)
    now[0] += 3.0
    clock.complete_move(chess.WHITE)
    # 10s - 3s + 2s increment = 9s remaining for White.
    assert clock.remaining_ms(chess.WHITE) == 9_000
    assert clock.remaining_ms(chess.BLACK) == 10_000

    # Black pauses after 4s; advancing time while paused must not burn clock.
    now[0] += 4.0
    clock.pause()
    now[0] += 50.0
    clock.tick()
    assert clock.remaining_ms(chess.BLACK) == 6_000

    # Resume and expire Black's flag.
    clock.resume()
    now[0] += 7.0
    clock.tick()
    assert flagged == [chess.BLACK]
    assert clock.remaining_ms(chess.BLACK) == 0


def test_play_view_setup_handoff_and_match_lifecycle(tmp_path, qtbot, monkeypatch):
    monkeypatch.setattr(
        "src.backend.play.ongoing_store.get_user_data_dir", lambda: str(tmp_path)
    )
    view = PlayView(engine_path="")
    qtbot.addWidget(view)

    # Handoff from Analysis auto-loads FEN and displays badge on Setup.
    sicilian_fen = "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    view.load_handoff_position(sicilian_fen, source=PositionSource.ANALYSIS)
    assert view.stack.currentIndex() == 1
    assert not view.setup_panel._handoff_badge.isHidden()

    # Start a match directly as White with no engine worker launched.
    setup = GameSetup(
        starting_fen=chess.STARTING_FEN,
        player_color=chess.WHITE,
        strength=preset_by_id("club"),
        clock=ClockConfig(300, 0),
        source=PositionSource.INITIAL,
    )
    view.start_match(setup)
    assert view.stack.currentIndex() == 2
    assert view._session is not None
    assert view.board.is_flipped is False

    # <2 plies: Abort exits cleanly back to Hub without saving a result.
    view._on_resign_or_abort()
    assert view.stack.currentIndex() == 0
    assert view._last_result is None
    view.shutdown()


def test_sidebar_highlights_play_by_page_index(qapp, qtbot):
    from src.constants import PAGE_HISTORY, PAGE_PLAY, PAGE_SETTINGS
    from src.gui.components.layout.sidebar import Sidebar

    sidebar = Sidebar()
    qtbot.addWidget(sidebar)

    for target in (PAGE_PLAY, PAGE_HISTORY, PAGE_SETTINGS):
        sidebar.set_active(target)
        checked = [
            sidebar._nav_specs[i][2]
            for i, btn in enumerate(sidebar._nav_buttons)
            if btn.isChecked()
        ]
        assert checked == [target]


def test_position_editor_places_erases_and_validates(qapp, qtbot):
    from src.gui.views.play import PositionEditorPanel

    editor = PositionEditorPanel()
    qtbot.addWidget(editor)

    assert editor.btn_apply.isEnabled() is True

    # Erase White king -> invalid, Play This Position disabled.
    editor._select_brush(None)
    editor._on_square_clicked(chess.E1)
    assert editor.btn_apply.isEnabled() is False

    # Place White king back on e1 -> valid again and apply emits FEN.
    editor._select_brush("K")
    editor._on_square_clicked(chess.E1)
    assert editor.btn_apply.isEnabled() is True

    applied = []
    editor.apply_requested.connect(lambda fen, c960: applied.append((fen, c960)))
    editor._emit_apply()
    assert len(applied) == 1
    assert applied[0][1] is False


def test_setup_defaults_chess960_and_premoves(qapp, qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(
        "src.backend.play.ongoing_store.get_user_data_dir", lambda: str(tmp_path)
    )
    view = PlayView(engine_path="")
    qtbot.addWidget(view)

    # Eval bar off by default; premoves on by default.
    assert view.setup_panel.chk_eval_bar.isChecked() is False
    assert view.setup_panel.chk_premoves.isChecked() is True
    assert GameSetup().show_eval_bar is False
    assert GameSetup().allow_premoves is True

    # Toggling Chess960 ON picks a valid random Chess960 position; OFF restores standard.
    view.setup_panel.chk_chess960.setChecked(True)
    assert view.setup_panel._chess960 is True
    assert view.setup_panel._chess960_id is not None
    assert 0 <= view.setup_panel._chess960_id <= 959
    assert chess.Board(view.setup_panel._fen, chess960=True).is_valid()

    view.setup_panel.chk_chess960.setChecked(False)
    assert view.setup_panel._chess960 is False
    assert view.setup_panel._fen == chess.STARTING_FEN

    # Premove queuing and execution while engine is thinking.
    setup = GameSetup(
        starting_fen=chess.STARTING_FEN,
        player_color=chess.WHITE,
        strength=preset_by_id("club"),
        clock=ClockConfig(300, 0),
        allow_premoves=True,
    )
    view.start_match(setup)
    assert view.board.eval_bar.isHidden() is True
    view.board._apply_eval_bar_visibility()
    assert view.board.eval_bar.isHidden() is True
    view._engine_thinking = True
    view._sync_ui()
    assert view.board._premove_mode is True
    assert view.board.interactive is True

    # Real press + drag + release on the Board widget queues a premove.
    def _sq_center(board_widget, square: int) -> tuple[float, float]:
        r, c = board_widget._sq_to_grid(square)
        sq_sz = board_widget.svg_widget.width() / 8.0
        return (c + 0.5) * sq_sz, (r + 0.5) * sq_sz

    view.board.resize(400, 400)
    view.board.svg_widget.resize(400, 400)
    x1, y1 = _sq_center(view.board, chess.E2)
    x2, y2 = _sq_center(view.board, chess.E4)
    view.board.handle_press(x1, y1)
    view.board.handle_move(x2, y2)
    view.board.handle_release(x2, y2)
    assert view._premove == (chess.E2, chess.E4)
    assert view.board._premove_squares == (chess.E2, chess.E4)
    assert not view.board.svg_widget.grab().isNull()

    view._engine_thinking = False
    assert view._try_execute_premove() is True
    assert view._session is not None
    assert view.board._premove_squares is None
    assert [m.uci() for m in view._session.board.move_stack] == ["e2e4"]

    # Cancelling invalidates _active_request_id so delayed commits are dropped.
    before_rid = view._active_request_id
    view._cancel_engine_request()
    assert view._active_request_id > before_rid

    # Resigning opens the centered popup OverlayCard via OverlayManager.
    view._session.apply_engine_move("e7e5")
    view._on_resign_or_abort()
    from src.gui.components import OverlayManager

    mgr = OverlayManager.for_window(view)
    assert mgr.is_open is True
    mgr.close_top()
    # Calling set_stats() with partial fields must not overwrite other KPIs.
    view.hub.set_stats(record="2W · 1D · 0L")
    view.hub.set_stats(mistakes="3", accuracy="67%")
    assert view.hub._stat_values["record"].text() == "2W · 1D · 0L"
    assert view.hub._stat_values["mistakes"].text() == "3"
    assert view.hub._stat_values["accuracy"].text() == "67%"
    # Verify _detect_local_opening resolves path_utils import cleanly.
    eco, opening = view._detect_local_opening()
    assert eco is None or isinstance(eco, str)
    assert opening is None or isinstance(opening, str)
    view.shutdown()


