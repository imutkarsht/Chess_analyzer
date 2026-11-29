"""Behavioural contract for the chess board.

These pin the interaction branches, the ``load_fen`` tri-state contract and the
``BoardConfig`` switches so a future board change fails here instead of in the app.
"""

import importlib
import types

import chess
import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtWidgets import QDialog

import src.gui.board.board as board_module
from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis
from src.gui.board import Board, BoardConfig
from src.utils.config import ConfigManager

PROMOTION_FEN = "8/P7/8/8/8/8/8/K6k w - - 0 1"
# Fischer Random position 3: the king starts on f1 and castles to g1. Loading this
# without the Chess960 flag silently loses the castling right.
CHESS960_FEN = "bqnnrkrb/pppppppp/8/8/8/8/PPPPPPPP/BQNNRKRB w KQkq - 0 1"


def _make(board_factory=Board):
    """Create a visible, laid-out board so coordinate maths has real geometry."""
    board = board_factory()
    board.resize(400, 400)
    board.show()
    for _ in range(3):
        board.board_container.layout().activate()
        board._enforce_square_board()
    return board


@pytest.fixture
def board(qapp):
    widget = _make()
    yield widget
    widget.deleteLater()


@pytest.fixture
def board_prefs(qapp):
    """Mutate the global board preferences and restore them afterwards."""
    config = ConfigManager()
    keys = (
        "board_show_coordinates",
        "board_show_classification",
        "board_show_best_move_arrow",
        "board_show_last_move",
        "board_show_eval_bar",
        "board_wheel_navigation",
    )
    original = {key: config.config.get(key) for key in keys}
    yield config
    for key, value in original.items():
        if value is None:
            config.config.pop(key, None)
        else:
            config.config[key] = value


def _square_center(widget, square):
    """Pixel centre of ``square`` inside the SVG layer, mirroring the hit-test maths."""
    if widget.svg_widget.width() <= 0:
        pytest.skip("board geometry unavailable")
    scale = widget.svg_widget.width() / 390.0
    file_idx = chess.square_file(square)
    rank_idx = chess.square_rank(square)
    if widget.is_flipped:
        grid_x, grid_y = 7 - file_idx, rank_idx
    else:
        grid_x, grid_y = file_idx, 7 - rank_idx
    return (
        (15 + grid_x * 45 + 22.5) * scale,
        (15 + grid_y * 45 + 22.5) * scale,
    )


def _press(widget, square):
    widget.handle_press(*_square_center(widget, square))


# --------------------------------------------------------------------------- interaction


def test_press_own_piece_selects_and_lists_legal_destinations(board):
    _press(board, chess.E2)

    assert board.selected_square == chess.E2
    assert set(board.legal_destinations) == {chess.E3, chess.E4}


def test_second_press_on_illegal_square_clears_selection_without_moving(board):
    _press(board, chess.E2)
    _press(board, chess.E5)

    assert board.selected_square is None
    assert board.legal_destinations == []
    assert board.board.fen() == chess.STARTING_FEN


def test_click_to_move_pushes_move_and_emits_fen(board):
    emitted = []
    board.move_made.connect(emitted.append)

    _press(board, chess.E2)
    _press(board, chess.E4)

    assert board.board.peek().uci() == "e2e4"
    assert board.selected_square is None
    assert emitted == [board.board.fen()]


def test_drag_below_threshold_keeps_click_semantics(board):
    x, y = _square_center(board, chess.E2)
    board.handle_press(x, y)
    board.handle_move(x + 2, y + 2)  # 2px < 5px threshold

    assert board.is_dragging is False


def test_drag_drop_without_animation_snaps_to_the_destination(
    qapp, board, monkeypatch
):
    from src.gui.theme import Motion

    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)

    board.attempt_move(chess.E2, chess.E4, animate=False)

    assert board.board.piece_at(chess.E4) is not None
    assert board._piece_transition_labels == []
    assert board._piece_transition_masks == []


def test_drag_release_on_legal_square_pushes_move(board):
    start = _square_center(board, chess.E2)
    board.handle_press(*start)
    board.handle_move(start[0] + 40, start[1] - 40)

    assert board.is_dragging is True

    board.handle_release(*_square_center(board, chess.E4))

    assert board.board.peek().uci() == "e2e4"
    assert board.is_dragging is False


def test_drag_release_outside_destination_snaps_back(board):
    start = _square_center(board, chess.E2)
    board.handle_press(*start)
    board.handle_move(start[0] + 40, start[1] - 40)
    board.handle_release(*_square_center(board, chess.H5))

    assert board.board.fen() == chess.STARTING_FEN


def test_promotion_picks_piece_via_dialog(board, monkeypatch):
    module = importlib.import_module(type(board).__module__)

    class _AcceptingDialog:
        selected_piece = chess.QUEEN

        def __init__(self, color, parent=None):
            self.color = color

        def exec(self):
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(module, "PromotionDialog", _AcceptingDialog)
    board.load_fen(PROMOTION_FEN)

    board.attempt_move(chess.A7, chess.A8)

    promoted = board.board.piece_at(chess.A8)
    assert promoted is not None
    assert promoted.piece_type == chess.QUEEN
    assert promoted.color == chess.WHITE


def test_flip_board_keeps_hit_testing_aligned(board):
    board.flip_board()

    assert board.is_flipped is True

    _press(board, chess.E2)
    assert board.selected_square == chess.E2


# --------------------------------------------------------------------------- overlays


def test_legal_move_dots_one_overlay_per_destination(board):
    _press(board, chess.E2)

    assert board.overlay_layout.count() == len(board.legal_destinations)


def test_legal_dots_hidden_when_disabled(board):
    board.set_show_legal_moves(False)
    _press(board, chess.E2)

    assert board.overlay_layout.count() == 0


def test_classification_badge_only_drawn_for_last_move_overlay(qapp):
    """Analysis badges replayed moves; Explorer badges the move just played."""
    analysis = _make(Board)
    analysis.attempt_move(chess.E2, chess.E4)
    analysis.last_move_classification = "Blunder"
    analysis.draw_interactive_overlays()
    assert analysis.overlay_layout.count() == 0

    explorer = _make(lambda: Board(BoardConfig(classification_overlay="last_move")))
    explorer.attempt_move(chess.E2, chess.E4)
    explorer.set_last_move_classification("Blunder")
    assert explorer.overlay_layout.count() == 1


# --------------------------------------------------------------------------- load_fen
# Tri-state: an explicit ``flipped`` overrides orientation, an omitted one preserves
# it. ``chess960`` omitted resets to standard chess (historic-analysis contract).


def test_load_fen_uses_explicit_flip_flag(qapp):
    board = _make()

    board.load_fen(chess.STARTING_FEN, True)
    assert board.is_flipped is True

    board.load_fen(chess.STARTING_FEN, False)
    assert board.is_flipped is False


def test_load_fen_preserves_orientation_when_flip_omitted(qapp):
    board = _make()
    board.flip_board()

    board.load_fen(chess.STARTING_FEN, chess960=False)

    assert board.is_flipped is True


def test_load_fen_clears_chess960_and_replay_state_by_default(qapp):
    board = _make()
    board.load_analysis_position(CHESS960_FEN, chess960=True)
    assert board.is_chess960 is True

    board.load_fen(chess.STARTING_FEN)

    assert board.is_chess960 is False
    assert board.board.chess960 is False
    assert board.game_moves == []


def test_load_fen_honours_chess960(qapp):
    board = _make()

    board.load_fen(CHESS960_FEN, chess960=True)

    assert board.board.chess960 is True
    assert any(board.board.is_castling(move) for move in board.board.legal_moves)


# --------------------------------------------------------------------------- configuration


def test_drag_can_be_disabled_by_config(qapp):
    board = _make(lambda: Board(BoardConfig(drag_and_drop=False)))
    start = _square_center(board, chess.E2)

    board.handle_press(*start)
    board.handle_move(start[0] + 40, start[1] - 40)

    assert board.is_dragging is False


def test_click_to_move_can_be_disabled_by_config(qapp):
    board = _make(lambda: Board(BoardConfig(click_to_move=False)))

    _press(board, chess.E2)
    _press(board, chess.E4)

    assert board.selected_square is None
    assert board.board.fen() == chess.STARTING_FEN


def test_coordinates_and_last_move_highlight_are_toggleable(qapp):
    plain = _make(lambda: Board(BoardConfig(show_coordinates=False, show_last_move=False)))
    plain.attempt_move(chess.E2, chess.E4)

    plain_svg = plain._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")
    assert b"<text" not in plain_svg
    assert b'opacity="0.35"' not in plain_svg

    decorated = _make(lambda: Board(BoardConfig(show_coordinates=True, show_last_move=True)))
    decorated.attempt_move(chess.E2, chess.E4)
    decorated_svg = decorated._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")
    assert b"<text" in decorated_svg
    assert b'opacity="0.35"' in decorated_svg


def test_refresh_settings_hides_coordinates(qapp, board_prefs):
    board = _make()
    board.refresh_settings()

    board_prefs.config["board_show_coordinates"] = False
    board.refresh_settings()
    hidden_svg = board._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")
    assert b"<text" not in hidden_svg

    board_prefs.config["board_show_coordinates"] = True
    board.refresh_settings()
    shown_svg = board._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")
    assert b"<text" in shown_svg


def test_refresh_settings_hides_last_move_highlight(qapp, board_prefs):
    board = _make()
    board.attempt_move(chess.E2, chess.E4)

    def svg() -> bytes:
        return board._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")

    assert b'opacity="0.35"' in svg()

    board_prefs.config["board_show_last_move"] = False
    board.refresh_settings()
    assert b'opacity="0.35"' not in svg()


def test_refresh_settings_hides_best_move_arrow(qapp, board_prefs):
    board = _make()
    board.set_best_move("e2e4")

    def svg() -> bytes:
        return board._generate_custom_board_svg({"light": "#fff", "dark": "#000"}, "")

    assert b'stroke-width="14"' in svg()

    board_prefs.config["board_show_best_move_arrow"] = False
    board.refresh_settings()
    assert b'stroke-width="14"' not in svg()


def test_eval_bar_respects_setting_and_host_visibility(qapp, board_prefs):
    board = _make()
    assert board.eval_bar.isHidden() is False

    board_prefs.config["board_show_eval_bar"] = False
    board.refresh_settings()
    assert board.eval_bar.isHidden() is True

    # Re-enabling the setting cannot override a host with no position.
    board.set_eval_bar_visible(False)
    board_prefs.config["board_show_eval_bar"] = True
    board.refresh_settings()
    assert board.eval_bar.isHidden() is True

    board.set_eval_bar_visible(True)
    assert board.eval_bar.isHidden() is False


def test_refresh_settings_hides_live_classification_badge(qapp, board_prefs):
    board = _make(lambda: Board(BoardConfig(classification_overlay="last_move")))
    board.attempt_move(chess.E2, chess.E4)
    board.set_last_move_classification("Blunder")
    assert board.overlay_layout.count() == 1

    board_prefs.config["board_show_classification"] = False
    board.refresh_settings()
    assert board.overlay_layout.count() == 0

    board_prefs.config["board_show_classification"] = True
    board.refresh_settings()
    assert board.overlay_layout.count() == 1


def test_refresh_settings_hides_replay_classification_badge(qapp, board_prefs):
    move = MoveAnalysis(1, 1, "e4", "e2e4", chess.STARTING_FEN, classification="Blunder")
    game = GameAnalysis("id", GameMetadata(), [move], "pgn")
    board = _make()
    board.load_game(game)
    board.set_position(0)
    assert board.overlay_layout.count() == 1

    board_prefs.config["board_show_classification"] = False
    board.refresh_settings()
    assert board.overlay_layout.count() == 0


def test_set_board_swaps_position_and_clears_analysis_state(qapp):
    board = _make()
    board.set_best_move("e2e4")
    board.last_move_classification = "Blunder"

    board.set_board(chess.Board(CHESS960_FEN, chess960=True))

    assert board.board.fen() == chess.Board(CHESS960_FEN, chess960=True).fen()
    assert board.is_chess960 is True
    assert board.best_move_uci is None
    assert board.last_move_classification is None
    assert board.selected_square is None


# --------------------------------------------------------------------------- wheel navigation


def _wheel_event(
    *,
    angle_y: int = 0,
    angle_x: int = 0,
    pixel_y: int = 0,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    phase: Qt.ScrollPhase = Qt.ScrollPhase.NoScrollPhase,
) -> QWheelEvent:
    return QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPoint(0, pixel_y),
        QPoint(angle_x, angle_y),
        Qt.MouseButton.NoButton,
        modifiers,
        phase,
        False,
    )


def _wheel_board() -> tuple[Board, list[int]]:
    board = _make(lambda: Board(BoardConfig(wheel_navigation=True)))
    emitted: list[int] = []
    board.wheel_navigate.connect(emitted.append)
    return board, emitted


def test_wheel_notches_emit_previous_and_next(qapp):
    board, emitted = _wheel_board()

    board.eventFilter(board.svg_widget, _wheel_event(angle_y=120))
    board.eventFilter(board.svg_widget, _wheel_event(angle_y=-120))

    assert emitted == [-1, 1]


def test_high_resolution_angle_events_accumulate_to_one_step(qapp):
    board, emitted = _wheel_board()

    for _ in range(3):
        board.eventFilter(board.svg_widget, _wheel_event(angle_y=40))

    assert emitted == [-1]


def test_pixel_deltas_accumulate_to_one_step(qapp, monkeypatch):
    board, emitted = _wheel_board()
    monkeypatch.setattr(board_module, "time", types.SimpleNamespace(monotonic=lambda: 0.0))

    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=20))
    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=20))
    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=10))

    assert emitted == [-1]


def test_pixel_gesture_cooldown_blocks_extra_steps(qapp, monkeypatch):
    board, emitted = _wheel_board()
    clock = {"now": 0.0}
    monkeypatch.setattr(
        board_module, "time", types.SimpleNamespace(monotonic=lambda: clock["now"])
    )

    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=50))
    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=50))
    assert emitted == [-1]

    clock["now"] = 1.0
    board.eventFilter(board.svg_widget, _wheel_event(pixel_y=50))
    assert emitted == [-1, -1]


def test_scroll_momentum_is_ignored(qapp):
    board, emitted = _wheel_board()

    board.eventFilter(
        board.svg_widget,
        _wheel_event(angle_y=120, phase=Qt.ScrollPhase.ScrollMomentum),
    )

    assert emitted == []


def test_modified_and_horizontal_wheels_are_ignored(qapp):
    board, emitted = _wheel_board()

    for modifiers in (
        Qt.KeyboardModifier.ControlModifier,
        Qt.KeyboardModifier.ShiftModifier,
    ):
        board.eventFilter(
            board.svg_widget, _wheel_event(angle_y=120, modifiers=modifiers)
        )
    board.eventFilter(board.svg_widget, _wheel_event(angle_x=120))

    assert emitted == []


def test_one_step_per_phased_gesture(qapp):
    board, emitted = _wheel_board()

    board.eventFilter(
        board.svg_widget, _wheel_event(phase=Qt.ScrollPhase.ScrollBegin)
    )
    board.eventFilter(
        board.svg_widget, _wheel_event(angle_y=120, phase=Qt.ScrollPhase.ScrollUpdate)
    )
    board.eventFilter(
        board.svg_widget, _wheel_event(angle_y=120, phase=Qt.ScrollPhase.ScrollUpdate)
    )
    board.eventFilter(board.svg_widget, _wheel_event(phase=Qt.ScrollPhase.ScrollEnd))
    board.eventFilter(
        board.svg_widget, _wheel_event(phase=Qt.ScrollPhase.ScrollBegin)
    )
    board.eventFilter(
        board.svg_widget, _wheel_event(angle_y=120, phase=Qt.ScrollPhase.ScrollUpdate)
    )

    assert emitted == [-1, -1]


def test_wheel_navigation_respects_setting_and_board_opt_in(qapp, board_prefs):
    opted_in, emitted = _wheel_board()
    board_prefs.config["board_wheel_navigation"] = False
    opted_in.refresh_settings()
    opted_in.eventFilter(opted_in.svg_widget, _wheel_event(angle_y=120))
    assert emitted == []

    default_board = _make()
    default_board.eventFilter(default_board.svg_widget, _wheel_event(angle_y=120))
    assert default_board._wheel_navigation is False
