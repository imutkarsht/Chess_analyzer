# SPDX-License-Identifier: GPL-3.0-only
"""Negative guards for named mate patterns."""

from __future__ import annotations

import chess

from src.backend.analysis.tactics.constants import TacticalTheme
from src.backend.analysis.tactics.motifs.context import MotifCtx, sliders
from src.backend.analysis.tactics.motifs.mates import (
    back_rank_mate_fact,
    boden_mate_fact,
    morphy_mate_fact,
    opera_mate_fact,
    single_checker,
    smothered_mate_fact,
)

QUIET = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
BACK_RANK_MATE = "R5k1/5ppp/8/8/8/8/8/6K1 b - - 0 1"
SMOTHERED_MATE = "6rk/5Npp/8/8/8/8/8/6K1 b - - 0 1"

_UNSET = object()


def _ctx(fen: str, *, king_sq=_UNSET) -> MotifCtx:
    board = chess.Board(fen)
    return MotifCtx(
        before=board,
        after=board,
        move=chess.Move.from_uci("a1a2"),
        color=chess.WHITE,
        piece=chess.Piece(chess.ROOK, chess.WHITE),
        enemy_color=chess.BLACK,
        enemy_king_sq=board.king(chess.BLACK) if king_sq is _UNSET else king_sq,
        sliders=sliders(board, chess.WHITE),
    )


def test_back_rank_mate_rejects_quiet_positions_and_missing_kings():
    assert back_rank_mate_fact(_ctx(QUIET)) is None
    assert back_rank_mate_fact(_ctx(BACK_RANK_MATE, king_sq=None)) is None
    assert back_rank_mate_fact(_ctx(BACK_RANK_MATE, king_sq=chess.E4)) is None


def test_back_rank_mate_rejects_a_knight_mate():
    assert back_rank_mate_fact(_ctx(SMOTHERED_MATE)) is None


def test_smothered_mate_rejects_quiet_and_rook_mates():
    assert smothered_mate_fact(_ctx(QUIET)) is None
    assert smothered_mate_fact(_ctx(BACK_RANK_MATE)) is None


def test_named_variants_reject_quiet_positions():
    quiet = _ctx(QUIET)

    assert morphy_mate_fact(quiet) is None
    assert opera_mate_fact(quiet) is None
    assert boden_mate_fact(quiet) is None


def test_single_checker_requires_mate_and_matching_piece():
    assert single_checker(_ctx(QUIET), chess.BISHOP) is False
    assert single_checker(_ctx(BACK_RANK_MATE), chess.BISHOP) is False
    assert single_checker(_ctx(SMOTHERED_MATE), chess.KNIGHT) is True


def test_mate_fact_metadata_points_at_the_mating_move():
    ctx = _ctx(BACK_RANK_MATE)
    fact = back_rank_mate_fact(ctx)

    assert fact is not None
    assert fact.motif == TacticalTheme.BACK_RANK_MATE.value
    assert fact.target_square == "a2"


def test_opera_mate_requires_back_rank_adjacent_rook_defended_by_bishop():
    # Classic Morphy Opera Game finish: Rd8# adjacent to Ke8, defended by Bg5.
    opera_board = chess.Board("3Rk3/3p1ppp/8/6B1/8/8/8/6K1 b - - 0 1")
    assert opera_board.is_checkmate()
    opera_ctx = MotifCtx(
        before=opera_board,
        after=opera_board,
        move=chess.Move.from_uci("d1d8"),
        color=chess.WHITE,
        piece=chess.Piece(chess.ROOK, chess.WHITE),
        enemy_color=chess.BLACK,
        enemy_king_sq=chess.E8,
        sliders=sliders(opera_board, chess.WHITE),
    )
    fact = opera_mate_fact(opera_ctx)
    assert fact is not None
    assert fact.motif == TacticalTheme.OPERA_MATE.value

    # Off-back-rank rook mate defended by a bishop must NOT be tagged Opera Mate.
    off_rank = chess.Board("7k/6R1/8/8/3B4/8/6p1/6K1 b - - 0 1")
    off_ctx = MotifCtx(
        before=off_rank,
        after=off_rank,
        move=chess.Move.from_uci("g6g7"),
        color=chess.WHITE,
        piece=chess.Piece(chess.ROOK, chess.WHITE),
        enemy_color=chess.BLACK,
        enemy_king_sq=off_rank.king(chess.BLACK),
        sliders=sliders(off_rank, chess.WHITE),
    )
    assert opera_mate_fact(off_ctx) is None
