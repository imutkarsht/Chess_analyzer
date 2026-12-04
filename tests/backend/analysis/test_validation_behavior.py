# SPDX-License-Identifier: GPL-3.0-only
"""Fact confirmation promotes only rules-proven or demonstrated tactics."""

from __future__ import annotations

import chess

from src.backend.analysis.tactics import confirm_facts
from src.backend.analysis.tactics.facts import TacticFact


def _fact(motif: str, **overrides) -> TacticFact:
    values = {"motif": motif, "role": "executed", "side": "white"}
    values.update(overrides)
    return TacticFact(**values)


def test_mate_motif_is_confirmed_only_on_checkmate():
    mate = _fact("back_rank_mate", target_square="a8")
    mate_board = chess.Board("R5k1/5ppp/8/8/8/8/8/6K1 b - - 0 1")
    quiet_board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")

    assert confirm_facts([mate], mate_board)[0].confidence == "confirmed"
    assert confirm_facts([mate], quiet_board)[0].confidence == "probable"


def test_objective_check_motifs_are_confirmed_by_check():
    fact = _fact("discovered_check")
    check_board = chess.Board("4k3/8/8/8/8/8/4R3/4K3 b - - 0 1")
    quiet_board = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")

    assert confirm_facts([fact], check_board)[0].confidence == "confirmed"
    assert confirm_facts([fact], quiet_board)[0].confidence == "probable"


def test_promotion_is_confirmed_by_the_rules():
    fact = _fact("promotion", target_square="a8")

    assert confirm_facts([fact], chess.Board())[0].confidence == "confirmed"


def test_sacrifice_requires_a_sacrifice_classification():
    fact = _fact("sacrifice")

    assert (
        confirm_facts([fact], chess.Board(), classification="Brilliant")[0].confidence
        == "confirmed"
    )
    assert (
        confirm_facts([fact], chess.Board(), classification="Good")[0].confidence
        == "probable"
    )


class _DoomedCache:
    def is_doomed(self, *_args):
        return True


def test_hanging_piece_is_confirmed_through_the_board_cache():
    fact = _fact("hanging_piece", target_square="e5")
    board = chess.Board(
        "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
    )

    confirmed = confirm_facts([fact], board, board_cache=_DoomedCache())

    assert confirmed[0].confidence == "confirmed"


def test_hanging_piece_without_a_target_is_not_confirmed():
    fact = _fact("hanging_piece")

    assert confirm_facts([fact], chess.Board())[0].confidence == "probable"
