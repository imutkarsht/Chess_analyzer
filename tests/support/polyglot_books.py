# SPDX-License-Identifier: GPL-3.0-only
"""Helpers for writing tiny synthetic Polyglot books in tests."""

from __future__ import annotations

import struct
from collections.abc import Iterable
from pathlib import Path

import chess
import chess.polyglot

_ENTRY = struct.Struct(">QHHI")


def raw_polyglot_move(move: chess.Move) -> int:
    """Encode a normal (non-castling) move as a Polyglot 16-bit move."""
    to_file = chess.square_file(move.to_square)
    to_rank = chess.square_rank(move.to_square)
    from_file = chess.square_file(move.from_square)
    from_rank = chess.square_rank(move.from_square)
    promotion = (move.promotion - 1) if move.promotion else 0
    return (
        to_file
        | (to_rank << 3)
        | (from_file << 6)
        | (from_rank << 9)
        | (promotion << 12)
    )


def write_polyglot_book(
    path: Path,
    entries: Iterable[tuple[int, int, int, int]],
) -> Path:
    """Write ``(key, raw_move, weight, learn)`` records sorted by key."""
    ordered = sorted(entries, key=lambda entry: (entry[0], entry[1]))
    path.write_bytes(b"".join(_ENTRY.pack(*entry) for entry in ordered))
    return path


def write_book_from_positions(
    path: Path,
    entries: Iterable[tuple[chess.Board, chess.Move, int]],
) -> Path:
    """Write book records from ``(position_before_move, move, weight)``."""
    records = []
    for board, move, weight in entries:
        key = chess.polyglot.zobrist_hash(board)
        records.append((key, raw_polyglot_move(move), int(weight), 0))
    return write_polyglot_book(path, records)
