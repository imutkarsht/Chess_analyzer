# SPDX-License-Identifier: GPL-3.0-only
"""Tests for building Polyglot books from PGN."""

from __future__ import annotations

import chess
import chess.polyglot

from src.backend.analysis.polyglot_build import (
    BookBuildOptions,
    build_book_from_pgn,
    encode_polyglot_move,
)

_PGN = """[Event "One"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. O-O 1-0

[Event "Two"]
[Result "1-0"]

1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. O-O 1-0

[Event "Three"]
[Result "0-1"]

1. h3 h6 0-1
"""


def _write_pgn(tmp_path) -> str:
    path = tmp_path / "games.pgn"
    path.write_text(_PGN, encoding="utf-8")
    return str(path)


def _reader(path):
    return chess.polyglot.open_reader(str(path))


def test_build_frequency_book_and_min_games(tmp_path):
    out = tmp_path / "book.bin"
    result = build_book_from_pgn(
        _write_pgn(tmp_path),
        str(out),
        BookBuildOptions(min_games=2, max_ply=20),
    )

    assert result.games == 3
    assert out.is_file()
    with _reader(out) as reader:
        entries = list(reader.find_all(chess.Board()))
    assert entries
    assert max(entry.weight for entry in entries) >= 2


def test_build_white_only_book(tmp_path):
    out = tmp_path / "white.bin"
    build_book_from_pgn(
        _write_pgn(tmp_path),
        str(out),
        BookBuildOptions(side="white", max_ply=2),
    )

    with _reader(out) as reader:
        start_entries = list(reader.find_all(chess.Board()))
    assert {entry.move.uci() for entry in start_entries} == {"e2e4", "h2h3"}

    board = chess.Board()
    board.push_uci("e2e4")
    with _reader(out) as reader:
        assert list(reader.find_all(board)) == []


def test_build_encodes_castling_as_polyglot_king_takes_rook(tmp_path):
    out = tmp_path / "castle.bin"
    build_book_from_pgn(
        _write_pgn(tmp_path),
        str(out),
        BookBuildOptions(max_ply=7),
    )

    board = chess.Board()
    for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6"):
        board.push_uci(uci)
    with _reader(out) as reader:
        entries = list(reader.find_all(board))
    assert any(entry.move == chess.Move.from_uci("e1g1") for entry in entries)


def test_cancelled_build_leaves_no_output(tmp_path):
    out = tmp_path / "cancelled.bin"
    try:
        build_book_from_pgn(
            _write_pgn(tmp_path),
            str(out),
            BookBuildOptions(),
            cancelled=lambda: True,
        )
    except RuntimeError:
        pass
    else:
        raise AssertionError("cancelled build must raise RuntimeError")
    assert not out.exists()


def test_encode_castling_uses_rook_square():
    board = chess.Board()
    for uci in ("e2e4", "e7e5", "g1f3", "b8c6", "f1c4", "g8f6"):
        board.push_uci(uci)
    move = board.parse_san("O-O")
    raw = encode_polyglot_move(board, move)
    to_square = raw & 0x3F
    from_square = (raw >> 6) & 0x3F
    assert from_square == chess.E1
    assert to_square == chess.H1
