# SPDX-License-Identifier: GPL-3.0-only
"""Sound-event emission contract for the interactive board.

User-driven moves and rejected attempts emit :attr:`Board.sound_event`;
replayed positions never do. Playback itself is owned by the resource
manager, so these tests assert the emitted event name only.
"""

from __future__ import annotations

import chess
import pytest

from src.gui.board import Board, BoardConfig
from src.utils.sound_events import (
    CAPTURE_SOUND,
    CASTLE_SOUND,
    ILLEGAL_SOUND,
    MOVE_SOUND,
)

CASTLE_FEN = "r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R w KQkq - 0 1"
CAPTURE_FEN = "4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1"
PROMOTION_FEN = "8/P7/8/8/8/8/7k/K7 w - - 0 1"


def _make():
    """Create a visible, laid-out board so coordinate maths has real geometry."""
    board = Board(BoardConfig())
    board.resize(400, 400)
    board.show()
    for _ in range(3):
        board.board_container.layout().activate()
        board._enforce_square_board()
    return board


@pytest.fixture
def board(qapp):
    widget = _make()
    events = []
    widget.sound_event.connect(events.append)
    yield widget, events
    widget.deleteLater()


def _square_center(widget, square):
    """Pixel centre of ``square``, mirroring the board's hit-test maths."""
    if widget.svg_widget.width() <= 0:
        pytest.skip("board geometry unavailable")
    scale = widget.svg_widget.width() / 390.0
    file_idx = chess.square_file(square)
    rank_idx = chess.square_rank(square)
    grid_x, grid_y = file_idx, 7 - rank_idx
    return (
        (15 + grid_x * 45 + 22.5) * scale,
        (15 + grid_y * 45 + 22.5) * scale,
    )


def test_legal_move_emits_plain_move_event(board):
    widget, events = board
    widget.attempt_move(chess.E2, chess.E4)

    assert widget.board.peek().uci() == "e2e4"
    assert events == [MOVE_SOUND]


def test_capture_move_emits_capture_event(board):
    widget, events = board
    widget.load_fen(fen=CAPTURE_FEN)
    widget.attempt_move(chess.E4, chess.D5)

    assert events == [CAPTURE_SOUND]


def test_castling_move_emits_castle_event(board):
    widget, events = board
    widget.load_fen(fen=CASTLE_FEN)
    widget.attempt_move(chess.E1, chess.G1)

    assert events == [CASTLE_SOUND]


def test_promotion_move_emits_move_event(board):
    """Promotion keeps the plain-move click until its own event exists."""
    widget, events = board
    widget.load_fen(fen=PROMOTION_FEN)
    widget.attempt_move(chess.A7, chess.A8, promotion=chess.QUEEN)

    assert events == [MOVE_SOUND]


def test_rejected_attempt_move_emits_illegal_event(board):
    widget, events = board
    widget.attempt_move(chess.E2, chess.E5)

    assert widget.board.fen() == chess.STARTING_FEN
    assert events == [ILLEGAL_SOUND]


def test_drag_release_on_legal_square_emits_event(board):
    widget, events = board
    start = _square_center(widget, chess.E2)
    widget.handle_press(*start)
    widget.handle_move(start[0] + 40, start[1] - 40)
    widget.handle_release(*_square_center(widget, chess.E4))

    assert widget.board.peek().uci() == "e2e4"
    assert events == [MOVE_SOUND]


def test_drag_release_outside_destination_emits_illegal(board):
    widget, events = board
    start = _square_center(widget, chess.E2)
    widget.handle_press(*start)
    widget.handle_move(start[0] + 40, start[1] - 40)
    widget.handle_release(*_square_center(widget, chess.H5))

    assert widget.board.fen() == chess.STARTING_FEN
    assert events == [ILLEGAL_SOUND]


def test_drag_cancelled_on_origin_square_stays_silent(board):
    """Dropping the piece back where it started is a cancel, not a rejection."""
    widget, events = board
    start = _square_center(widget, chess.E2)
    widget.handle_press(*start)
    widget.handle_move(start[0] + 40, start[1] - 40)
    widget.handle_release(*start)

    assert widget.board.fen() == chess.STARTING_FEN
    assert events == []


def test_click_to_move_emits_event(board):
    widget, events = board
    widget.handle_press(*_square_center(widget, chess.E2))
    widget.handle_press(*_square_center(widget, chess.E4))

    assert widget.board.peek().uci() == "e2e4"
    assert events == [MOVE_SOUND]


def test_load_fen_replays_no_sound(board):
    """Position loads and replay pushes never emit sound events."""
    widget, events = board
    widget.load_fen(fen=CASTLE_FEN)
    # Direct board pushes are the replay path (explorer resync, navigation).
    move = widget.board.parse_san("O-O")
    widget.board.push(move)
    widget.update_board()

    assert events == []
