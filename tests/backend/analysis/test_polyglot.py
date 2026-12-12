"""Tests for the Polyglot opening book manager."""
from unittest.mock import MagicMock, patch

import chess

from src.backend.analysis.polyglot_book import PolyglotBookManager
from src.backend.analysis.polyglot_library import (
    PolyglotBookService,
    make_book_descriptor,
)
from tests.support.polyglot_books import write_book_from_positions


def test_polyglot_manager_init():
    mgr = PolyglotBookManager("/fake/path.bin")
    assert mgr.book_path == "/fake/path.bin"
    assert mgr.reader is None
    assert not mgr.is_available()


@patch("os.path.exists")
@patch("os.path.isfile")
@patch("chess.polyglot.open_reader")
def test_polyglot_manager_open_success(mock_open_reader, mock_isfile, mock_exists):
    mock_exists.return_value = True
    mock_isfile.return_value = True
    mock_reader = MagicMock()
    mock_open_reader.return_value = mock_reader

    mgr = PolyglotBookManager("/fake/path.bin")
    assert mgr.open() is True
    assert mgr.reader == mock_reader
    mock_open_reader.assert_called_once_with("/fake/path.bin")


@patch("os.path.exists")
@patch("os.path.isfile")
@patch("chess.polyglot.open_reader")
def test_polyglot_manager_open_failure(mock_open_reader, mock_isfile, mock_exists):
    mock_exists.return_value = True
    mock_isfile.return_value = True
    mock_open_reader.side_effect = Exception("Cannot open file")

    mgr = PolyglotBookManager("/fake/path.bin")
    assert mgr.open() is False
    assert mgr.reader is None


@patch("os.path.exists")
@patch("os.path.isfile")
@patch("chess.polyglot.open_reader")
def test_polyglot_manager_process_move_success(mock_open_reader, mock_isfile, mock_exists):
    mock_exists.return_value = True
    mock_isfile.return_value = True
    mock_reader = MagicMock()
    mock_open_reader.return_value = mock_reader

    # Mock entry responses
    mock_entry1 = MagicMock()
    mock_entry1.move = chess.Move.from_uci("e2e4")
    mock_entry1.weight = 1
    mock_entry2 = MagicMock()
    mock_entry2.move = chess.Move.from_uci("d2d4")
    mock_entry2.weight = 2
    mock_reader.find_all.return_value = [mock_entry1, mock_entry2]

    mgr = PolyglotBookManager("/fake/path.bin")

    # Process valid book move
    result = mgr.process_move(chess.STARTING_FEN, "e2e4", 1)
    assert result.is_book is True
    assert result.book_move_count == 1
    assert "e2e4" in result.candidate_moves
    assert "d2d4" in result.candidate_moves
    assert result.candidate_weights["e2e4"] == 1
    called_board = mock_reader.find_all.call_args.args[0]
    assert called_board.fen() == chess.STARTING_FEN
    assert mock_reader.find_all.call_args.kwargs["minimum_weight"] == 1

    # Reset traversal state
    mgr.reset()
    assert mgr._count == 0
    assert mgr._exited is False


@patch("os.path.exists")
@patch("os.path.isfile")
@patch("chess.polyglot.open_reader")
def test_polyglot_manager_uses_chess960_board(
    mock_open_reader, mock_isfile, mock_exists
):
    mock_exists.return_value = True
    mock_isfile.return_value = True
    mock_reader = MagicMock()
    mock_open_reader.return_value = mock_reader
    mock_reader.find_all.return_value = []
    board = chess.Board.from_chess960_pos(518)
    mgr = PolyglotBookManager("/fake/path.bin")

    result = mgr.process_move(board.fen(), "g1f3", 1, chess960=True)

    assert result.is_book is False
    called_board = mock_reader.find_all.call_args.args[0]
    assert called_board.chess960 is True


@patch("os.path.exists")
@patch("os.path.isfile")
@patch("chess.polyglot.open_reader")
def test_polyglot_manager_process_move_exit(mock_open_reader, mock_isfile, mock_exists):
    mock_exists.return_value = True
    mock_isfile.return_value = True
    mock_reader = MagicMock()
    mock_open_reader.return_value = mock_reader
    mock_reader.find_all.return_value = []  # No moves found -> exit book

    mgr = PolyglotBookManager("/fake/path.bin")

    # Process move leading to non-book position
    result = mgr.process_move(chess.STARTING_FEN, "h2h3", 1)
    assert result.is_book is False
    assert result.book_exit_move == 1

    # Subsequent moves should instantly report exit
    result2 = mgr.process_move(chess.STARTING_FEN, "e2e4", 2)
    assert result2.is_book is False
    assert result2.book_exit_move == 1


def test_polyglot_manager_uses_multi_book_service(tmp_path):
    board = chess.Board()
    path = write_book_from_positions(
        tmp_path / "service.bin",
        [
            (board, chess.Move.from_uci("e2e4"), 60),
            (board, chess.Move.from_uci("d2d4"), 40),
        ],
    )
    service = PolyglotBookService(
        [make_book_descriptor("Service", str(path))]
    )
    mgr = PolyglotBookManager(service=service)

    result = mgr.process_move(chess.STARTING_FEN, "e2e4", 1)

    assert result.is_book is True
    assert result.candidate_moves == ["e2e4", "d2d4"]
    assert result.candidate_weights == {"e2e4": 60, "d2d4": 40}
    mgr.close()
