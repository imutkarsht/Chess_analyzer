# SPDX-License-Identifier: GPL-3.0-only
"""Behaviour lock for move classification.

The golden file pins representative classifications and explanations. Threshold
changes, priority changes, or wording changes must be reviewed deliberately.
"""

from __future__ import annotations

from src.backend.analysis.move_classifier import classify_move
from src.backend.storage.models import MoveAnalysis
from tests.support.factories import STARTING_FEN
from tests.support.golden import assert_golden

GREEK_GIFT_FEN = "r1bq1rk1/pppn1ppp/4p3/3p4/2PP4/2NBPN2/PP3PPP/R1BQK2R w KQ - 0 8"


def _classify(
    *,
    san: str = "Nf3",
    uci: str = "g1f3",
    best_move: str = "g1f3",
    wpl: float = 0.0,
    side: str = "white",
    **overrides,
) -> MoveAnalysis:
    values = {
        "move_number": 1,
        "ply": 1,
        "san": san,
        "uci": uci,
        "fen_before": STARTING_FEN,
        "win_chance_before": 0.5,
        "win_chance_after": 0.5,
        "best_move": best_move,
        "eval_before_cp": 0,
        "eval_after_cp": 0,
    }
    values.update(overrides)
    multi_pvs = values.pop("multi_pvs", None)
    move = MoveAnalysis(**values)
    move.multi_pvs = multi_pvs or []
    classify_move(move, wpl=wpl, side=side, multi_pvs=multi_pvs)
    return move


def _case(name: str, **kwargs) -> dict:
    move = _classify(**kwargs)
    return {
        "name": name,
        "classification": move.classification,
        "explanation": move.explanation,
    }


def _snapshot() -> dict:
    return {
        "cases": [
            _case("checkmate", san="Qxf7#", uci="d1f7", best_move="d1f7"),
            _case(
                "missed_mate",
                san="Be3",
                uci="c1e3",
                best_move="d1h5",
                wpl=0.3,
                eval_before_mate=2,
                eval_after_mate=None,
                win_chance_before=1.0,
                win_chance_after=0.7,
            ),
            _case(
                "brilliant_sacrifice",
                san="Bxh7+",
                uci="d3h7",
                best_move="d3h7",
                fen_before=GREEK_GIFT_FEN,
                win_chance_before=0.58,
                win_chance_after=0.75,
                eval_before_cp=50,
                eval_after_cp=180,
            ),
            _case("best_move"),
            _case(
                "great_only_move",
                win_chance_before=0.79,
                win_chance_after=0.8,
                multi_pvs=[{"cp": 800, "mate": None}, {"cp": 0, "mate": None}],
            ),
            _case(
                "winning_position_maintained",
                win_chance_before=0.98,
                win_chance_after=0.995,
                eval_before_cp=800,
                eval_after_cp=900,
                wpl=0.2,
            ),
            _case(
                "still_crushing_not_blunder",
                best_move="d2d4",
                win_chance_before=0.98,
                win_chance_after=0.95,
                eval_after_cp=800,
                wpl=0.3,
            ),
            _case(
                "miss",
                best_move="d2d4",
                win_chance_before=0.8,
                win_chance_after=0.5,
                eval_after_cp=100,
                wpl=0.3,
            ),
            _case(
                "blunder",
                best_move="d2d4",
                win_chance_before=0.7,
                win_chance_after=0.3,
                eval_after_cp=-200,
                wpl=0.4,
            ),
            _case(
                "mistake",
                best_move="d2d4",
                win_chance_before=0.6,
                win_chance_after=0.55,
                wpl=0.1,
            ),
            _case(
                "inaccuracy",
                best_move="d2d4",
                win_chance_before=0.6,
                win_chance_after=0.55,
                wpl=0.05,
            ),
            _case(
                "good",
                best_move="d2d4",
                win_chance_before=0.6,
                win_chance_after=0.58,
                wpl=0.02,
            ),
            _case(
                "excellent",
                best_move="d2d4",
                win_chance_before=0.6,
                win_chance_after=0.59,
                wpl=0.019,
            ),
        ]
    }


def test_classification_matches_the_reviewed_golden():
    assert_golden(_snapshot(), "classification/cases.json")


def test_checkmate_has_priority_over_every_loss_threshold():
    move = _classify(san="Qxf7#", uci="d1f7", best_move="d1f7", wpl=1.0)

    assert move.classification == "Best"
    assert move.explanation == "Delivered checkmate!"


def test_missed_mate_has_priority_over_blunder_thresholds():
    move = _classify(
        san="Be3",
        uci="c1e3",
        best_move="d1h5",
        wpl=0.8,
        eval_before_mate=2,
        eval_after_mate=None,
        win_chance_before=1.0,
        win_chance_after=0.2,
    )

    assert move.classification == "Miss"
    assert move.explanation == "Missed a forced checkmate."


def test_black_blunder_mirrors_the_white_case():
    white = _classify(
        best_move="d2d4",
        win_chance_before=0.7,
        win_chance_after=0.3,
        eval_after_cp=-200,
        wpl=0.4,
    )
    black = _classify(
        san="Nf6",
        uci="g8f6",
        best_move="d7d5",
        side="black",
        win_chance_before=0.3,
        win_chance_after=0.7,
        eval_after_cp=200,
        wpl=0.4,
    )

    assert white.classification == black.classification == "Blunder"


def test_overwhelming_advantage_suppresses_blunder_labels():
    move = _classify(
        best_move="d2d4",
        win_chance_before=0.98,
        win_chance_after=0.95,
        eval_after_cp=800,
        wpl=0.3,
    )

    assert move.classification == "Good"
