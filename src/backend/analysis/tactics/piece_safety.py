"""
Piece-safety analysis built on legal moves and static exchange evaluation.

Static attacker maps answer "who attacks this square"; this module answers the
only question that matters for tactics: "can the opponent win this piece with a
legal move, and can its owner save it?" That distinction removes the classic
false positives from pinned attackers, checks and illegal king captures.

Zero Qt dependencies -- headless and independently testable.
"""

from __future__ import annotations

from typing import Any

import chess

from src.backend.analysis.tactics.board_utils import (
    captured_piece,
    legal_defenders,
    piece_value,
)
from src.backend.analysis.tactics.constants import PIECE_NAMES, PIECE_VALUES
from src.backend.analysis.tactics.see import (
    legal_captures_on_square,
    static_exchange_evaluation,
)


def piece_loss_evidence(
    board: chess.Board,
    square: chess.Square,
    color: chess.Color,
) -> dict[str, Any]:
    """
    Evidence that the piece on ``square`` belonging to ``color`` can be won.

    ``lost`` is true only when a legal capture yields a positive SEE for the
    opponent. The representative punishing move is the cheapest legal attacker.
    """
    empty = {
        "lost": False,
        "best_gain_cp": 0,
        "punishing_move": None,
        "punishing_uci": None,
        "is_undefended": False,
        "attacker_count": 0,
        "defender_count": 0,
    }

    piece = board.piece_at(square)
    if piece is None or piece.color != color or piece.piece_type == chess.KING:
        return empty

    enemy_color = not color

    # En passant removes a pawn that is not on the move's destination square,
    # so it has to be handled before the ordinary capture scan.
    en_passant = _en_passant_capture_on(board, square, enemy_color)
    if en_passant is not None:
        defender_count = len(legal_defenders(board, color, square))
        return {
            "lost": True,
            "best_gain_cp": 100,
            "punishing_move": en_passant,
            "punishing_uci": en_passant.uci(),
            "is_undefended": defender_count == 0,
            "attacker_count": 1,
            "defender_count": defender_count,
        }

    captures = legal_captures_on_square(board, square, enemy_color)
    if not captures:
        return empty

    see_gain = static_exchange_evaluation(board, square, enemy_color, captures=captures)
    punishing_move = captures[0]
    defender_count = len(legal_defenders(board, color, square))

    return {
        "lost": see_gain > 0,
        "best_gain_cp": max(0, see_gain),
        "punishing_move": punishing_move,
        "punishing_uci": punishing_move.uci(),
        "is_undefended": defender_count == 0,
        "attacker_count": len(captures),
        "defender_count": defender_count,
    }


def is_piece_lost(
    board: chess.Board,
    square: chess.Square,
    color: chess.Color,
) -> bool:
    """True when the opponent can win the piece on ``square`` by legal captures."""
    return piece_loss_evidence(board, square, color)["lost"]


def can_save_piece(board: chess.Board, square: chess.Square, color: chess.Color) -> bool:
    """
    True when the owner has a legal move that prevents the piece from being won.

    The check covers moving the piece, defending it, blocking the attack and
    counter-attacking. ``board.turn`` is set to ``color`` on a copy if needed.
    """
    piece = board.piece_at(square)
    if piece is None or piece.color != color:
        return False

    work = board.copy(stack=False)
    if work.turn != color:
        work.turn = color

    sq_mask = chess.BB_SQUARES[square]
    # Probe moves of the threatened piece first since fleeing to a safe square
    # immediately avoids scanning every unrelated legal move.
    candidate_moves = list(work.generate_legal_moves(from_mask=sq_mask))
    candidate_moves.extend(work.generate_legal_moves(from_mask=chess.BB_ALL ^ sq_mask))

    for move in candidate_moves:
        moved_target = move.to_square if move.from_square == square else square
        work.push(move)
        try:
            if move.from_square == square:
                if work.piece_at(moved_target) and not is_piece_lost(
                    work, moved_target, color
                ):
                    return True
            elif not is_piece_lost(work, square, color):
                return True
        finally:
            work.pop()

    return False


def is_piece_doomed(board: chess.Board, square: chess.Square, color: chess.Color) -> bool:
    """True when the piece is lost and its owner cannot save it with one move."""
    if not is_piece_lost(board, square, color):
        return False
    return not can_save_piece(board, square, color)


def _is_routine_recapture(
    board: chess.Board,
    square: chess.Square,
    last_move: chess.Move | None,
    board_before: chess.Board | None,
) -> bool:
    """True for an equal-or-better recapture on the square just captured."""
    if last_move is None or board_before is None or last_move.to_square != square:
        return False

    captured = captured_piece(board_before, last_move)
    current = board.piece_at(square)
    if captured is None or current is None:
        return False

    captured_value = PIECE_VALUES.get(captured.piece_type, 0)
    current_value = PIECE_VALUES.get(current.piece_type, 0)
    return captured_value >= current_value


def get_lost_pieces(
    board: chess.Board,
    color: chess.Color,
    last_move: chess.Move | None = None,
    board_before: chess.Board | None = None,
) -> list[dict[str, Any]]:
    """
    All pieces of ``color`` that can be won by the opponent on ``board``.

    Routine equal-or-better recaptures on ``last_move.to_square`` are excluded so
    normal trades are never reported as hanging pieces.

    When the owner is in check, static hanging detection is not meaningful: the
    check must be answered first. This is what removes the classic
    "piece in check position is hanging" false positive.
    """
    if board.turn == color and board.is_check():
        return []

    lost: list[dict[str, Any]] = []

    for square, piece in board.piece_map().items():
        if piece.color != color or piece.piece_type == chess.KING:
            continue

        evidence = piece_loss_evidence(board, square, color)
        if not evidence["lost"]:
            continue
        if _is_routine_recapture(board, square, last_move, board_before):
            continue

        punishing_move = evidence["punishing_move"]
        punishing_san = None
        attacked_by_lesser = False
        if punishing_move is not None:
            attacked_by_lesser = piece_value(
                board, punishing_move.from_square
            ) < PIECE_VALUES.get(piece.piece_type, 0)
            try:
                punishing_san = board.san(punishing_move)
            except Exception:  # noqa: BLE001 - malformed positions must not crash
                punishing_san = None

        lost.append(
            {
                "square": chess.square_name(square),
                "square_index": square,
                "piece_name": PIECE_NAMES.get(piece.piece_type, "piece"),
                "piece_type": piece.piece_type,
                "is_undefended": evidence["is_undefended"],
                "attacked_by_lesser": attacked_by_lesser,
                "attacker_count": evidence["attacker_count"],
                "defender_count": evidence["defender_count"],
                "enemy_see_gain": evidence["best_gain_cp"],
                "punishing_uci": evidence["punishing_uci"],
                "punishing_san": punishing_san,
            }
        )

    return lost


class TacticsBoardCache:
    """Per-game cache sharing lost-piece and doomed-piece queries across a ply and sides."""

    def __init__(self) -> None:
        self._lost_cache: dict[tuple[tuple[int, ...], chess.Color], list[dict[str, Any]]] = {}
        self._doomed_cache: dict[tuple[tuple[int, ...], chess.Square, chess.Color], bool] = {}

    @staticmethod
    def _board_key(board: chess.Board) -> tuple[int, ...]:
        return (
            board.occupied_co[chess.WHITE],
            board.occupied_co[chess.BLACK],
            board.pawns,
            board.knights,
            board.bishops,
            board.rooks,
            board.queens,
            board.kings,
            int(board.turn),
            board.ep_square if board.ep_square is not None else -1,
            board.castling_rights,
        )

    def lost_pieces(
        self,
        board: chess.Board,
        color: chess.Color,
        last_move: chess.Move | None = None,
        board_before: chess.Board | None = None,
    ) -> list[dict[str, Any]]:
        key = (self._board_key(board), color)
        base = self._lost_cache.get(key)
        if base is None:
            base = get_lost_pieces(board, color)
            self._lost_cache[key] = base
        if last_move is None or board_before is None:
            return base
        return [
            item
            for item in base
            if not _is_routine_recapture(
                board, item["square_index"], last_move, board_before
            )
        ]

    def is_doomed(
        self,
        board: chess.Board,
        square: chess.Square,
        color: chess.Color,
    ) -> bool:
        key = (self._board_key(board), square, color)
        cached = self._doomed_cache.get(key)
        if cached is not None:
            return cached
        result = is_piece_doomed(board, square, color)
        self._doomed_cache[key] = result
        return result


def _en_passant_capture_on(
    board: chess.Board,
    square: chess.Square,
    attacking_color: chess.Color,
) -> chess.Move | None:
    """A legal en passant capture that removes the pawn on ``square``."""
    ep_square = board.ep_square
    if ep_square is None:
        return None
    ep_rank = 5 if attacking_color == chess.WHITE else 2
    cap_rank = 4 if attacking_color == chess.WHITE else 3
    if (
        chess.square_rank(ep_square) != ep_rank
        or chess.square(chess.square_file(ep_square), cap_rank) != square
    ):
        return None

    work = board
    if work.turn != attacking_color:
        work = board.copy(stack=False)
        work.turn = attacking_color

    pawns = work.pawns & work.occupied_co[attacking_color]
    for move in work.generate_legal_moves(
        from_mask=pawns, to_mask=chess.BB_SQUARES[ep_square]
    ):
        if work.is_en_passant(move):
            return move
    return None
