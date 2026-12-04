# SPDX-License-Identifier: GPL-3.0-only
"""Pin and skewer detection and their confirmation rules."""

from __future__ import annotations

import chess

from src.backend.analysis.tactics import confirm_facts, detect_candidates

PIN_FEN = "r1bqkbnr/pp2pppp/2n5/3p4/4P3/8/PPPPBPPP/RNBQK1NR w KQkq - 0 4"
SKEWER_FEN = "7q/6k1/8/8/8/8/8/2B3K1 w - - 0 1"


def _facts(fen: str, uci: str, color: chess.Color):
    before = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    after = before.copy(stack=False)
    after.push(move)
    return before, move, after, detect_candidates(before, after, move, color)


def test_pin_reports_both_sides_of_the_alignment():
    _, _, _, facts = _facts(PIN_FEN, "e2b5", chess.WHITE)

    pin = next(fact for fact in facts if fact.motif == "pin")

    assert pin.evidence == "line b5-c6-e8"
    assert set(pin.targets) == {"c6", "e8"}


def test_skewer_reports_the_rear_target():
    _, _, _, facts = _facts(SKEWER_FEN, "c1b2", chess.WHITE)

    skewer = next(fact for fact in facts if fact.motif == "skewer")

    assert skewer.evidence == "line b2-g7-h8"
    assert skewer.target_square == "h8"


def test_skewer_is_confirmed_only_when_the_line_actually_opens():
    _, _, after, facts = _facts(SKEWER_FEN, "c1b2", chess.WHITE)
    skewer = next(fact for fact in facts if fact.motif == "skewer")

    confirmed = confirm_facts(
        [skewer], after, engine_pv=["g7f8", "b2h8"]
    )
    undemonstrated = confirm_facts([skewer], after, engine_pv=["g7f8"])

    assert confirmed[0].confidence == "confirmed"
    assert undemonstrated[0].confidence == "probable"


def test_pin_without_a_consequence_stays_probable():
    _, _, after, facts = _facts(PIN_FEN, "e2b5", chess.WHITE)
    pin = next(fact for fact in facts if fact.motif == "pin")

    confirmed = confirm_facts([pin], after)

    assert confirmed[0].confidence == "probable"
