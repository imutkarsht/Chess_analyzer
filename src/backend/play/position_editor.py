# SPDX-License-Identifier: GPL-3.0-only
"""Position editor mutators and legality validation wrapping python-chess."""

from __future__ import annotations

from dataclasses import dataclass

import chess

_STATUS_MESSAGES: tuple[tuple[int, str], ...] = (
    (chess.STATUS_NO_WHITE_KING, "Missing White king."),
    (chess.STATUS_NO_BLACK_KING, "Missing Black king."),
    (chess.STATUS_TOO_MANY_KINGS, "Too many kings on the board."),
    (chess.STATUS_TOO_MANY_WHITE_PIECES, "Too many White pieces on the board."),
    (chess.STATUS_TOO_MANY_BLACK_PIECES, "Too many Black pieces on the board."),
    (chess.STATUS_PAWNS_ON_BACKRANK, "Pawns cannot be placed on the 1st or 8th rank."),
    (chess.STATUS_OPPOSITE_CHECK, "The side not to move cannot already be in check."),
    (chess.STATUS_IMPOSSIBLE_CHECK, "The position contains an impossible check."),
    (chess.STATUS_TOO_MANY_WHITE_PAWNS, "More than 8 White pawns on the board."),
    (chess.STATUS_TOO_MANY_BLACK_PAWNS, "More than 8 Black pawns on the board."),
    (chess.STATUS_BAD_CASTLING_RIGHTS, "Castling rights do not match king/rook positions."),
    (chess.STATUS_INVALID_EP_SQUARE, "Invalid en passant square."),
)


@dataclass(frozen=True)
class PositionValidation:
    is_valid: bool
    errors: tuple[str, ...] = ()


def validate_position(board: chess.Board) -> PositionValidation:
    """Validate a custom board position using ``chess.Board.status()``."""
    status = board.status()
    if status != chess.STATUS_VALID:
        errors: list[str] = []
        for flag, message in _STATUS_MESSAGES:
            if status & flag:
                errors.append(message)
        if not errors:
            errors.append("Position is not legal.")
        return PositionValidation(is_valid=False, errors=tuple(errors))

    if board.is_checkmate():
        return PositionValidation(
            is_valid=False, errors=("Game is already over (checkmate).",)
        )
    if board.is_stalemate():
        return PositionValidation(
            is_valid=False, errors=("Game is already over (stalemate).",)
        )
    if board.is_insufficient_material():
        return PositionValidation(
            is_valid=False,
            errors=("Game is already over (insufficient material).",),
        )
    return PositionValidation(is_valid=True)


def validate_fen(fen: str, *, chess960: bool = False) -> tuple[chess.Board | None, PositionValidation]:
    """Parse a FEN string and return ``(board, validation)``."""
    text = (fen or "").strip()
    if not text:
        return None, PositionValidation(is_valid=False, errors=("FEN is empty.",))
    try:
        board = chess.Board(text, chess960=chess960)
    except ValueError as exc:
        return None, PositionValidation(is_valid=False, errors=(str(exc),))
    return board, validate_position(board)


def set_piece_at(
    board: chess.Board,
    square: int,
    piece: chess.Piece | None,
) -> chess.Board:
    """Place or erase a piece on a copy of ``board`` and clean castling rights."""
    updated = board.copy(stack=False)
    updated.set_piece_at(square, piece)
    updated.castling_rights = updated.clean_castling_rights()
    return updated


def clear_board(*, chess960: bool = False) -> chess.Board:
    """Return an empty board ready for piece placement."""
    board = chess.Board.empty()
    board.chess960 = chess960
    board.turn = chess.WHITE
    return board
