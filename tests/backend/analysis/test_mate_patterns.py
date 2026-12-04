# SPDX-License-Identifier: GPL-3.0-only
"""Named checkmate patterns stay detectable from real final positions."""

from __future__ import annotations

import chess
import pytest

from src.backend.analysis.tactics import confirm_facts, detect_candidates

CASES = (
    (
        "back_rank_mate",
        "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1",
        "a1a8",
        chess.WHITE,
        "king trapped on the back rank",
    ),
    (
        "smothered_mate",
        "6rk/6pp/8/4N3/8/8/8/6K1 w - - 0 1",
        "e5f7",
        chess.WHITE,
        "knight mates a smothered king",
    ),
)


@pytest.mark.parametrize(("motif", "fen", "uci", "color", "evidence"), CASES)
def test_named_mate_pattern_is_detected(motif, fen, uci, color, evidence):
    before = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    after = before.copy(stack=False)
    after.push(move)

    facts = detect_candidates(before, after, move, color)
    mate = next(fact for fact in facts if fact.motif == motif)

    assert after.is_checkmate() is True
    assert mate.evidence == evidence
    assert mate.target_square == chess.square_name(move.to_square)


def test_back_rank_mate_is_confirmed_by_the_rules():
    board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    move = chess.Move.from_uci("a1a8")
    after = board.copy(stack=False)
    after.push(move)
    fact = next(
        fact for fact in detect_candidates(board, after, move, chess.WHITE)
        if fact.motif == "back_rank_mate"
    )

    confirmed = confirm_facts([fact], after)

    assert confirmed[0].confidence == "confirmed"


def test_mate_patterns_are_not_reported_without_checkmate():
    before = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    move = chess.Move.from_uci("a1a7")
    after = before.copy(stack=False)
    after.push(move)

    motifs = {
        fact.motif for fact in detect_candidates(before, after, move, chess.WHITE)
    }

    assert "back_rank_mate" not in motifs
    assert "smothered_mate" not in motifs
