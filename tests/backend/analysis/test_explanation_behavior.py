# SPDX-License-Identifier: GPL-3.0-only
"""Behaviour lock for deterministic move explanations.

Goldens pin the reviewed offline wording and the facts it is allowed to claim.
The LLM path is not tested here; validation and fallback are.
"""

from __future__ import annotations

import chess

from src.backend.analysis.tactics.explanation import (
    build_explanation_plan,
    format_plan_offline,
)
from src.backend.analysis.tactics.insight import (
    build_move_insight,
    format_move_insight_offline,
)
from src.backend.storage.models import GameMetadata, MoveAnalysis
from tests.support.factories import STARTING_FEN
from tests.support.golden import assert_golden

METADATA = GameMetadata(
    white="White Player",
    black="Black Player",
    white_elo="1500",
    black_elo="1400",
)


def _legal_mate_insight(classification: str = "Blunder", **overrides):
    """The 5.Nxe5 move from Legal's mate and its refutation."""
    board = chess.Board()
    for san in ("e4", "e5", "Nf3", "Nc6", "Bc4", "d6", "Nc3", "Bg4"):
        board.push_san(san)
    fen_before = board.fen()
    values = {
        "move_number": 5,
        "ply": 8,
        "san": "Nxe5",
        "uci": board.parse_san("Nxe5").uci(),
        "fen_before": fen_before,
        "classification": classification,
    }
    values.update(overrides)
    played = MoveAnalysis(**values)
    reply_board = chess.Board(fen_before)
    reply_board.push_san("Nxe5")
    reply = MoveAnalysis(
        5,
        9,
        "Bxd1",
        reply_board.parse_san("Bxd1").uci(),
        reply_board.fen(),
        classification="Blunder",
        multi_pvs=[{"pv": ["g4d1"], "cp": 0, "mate": None}],
    )
    return build_move_insight([played, reply], 0, metadata=METADATA)


def _check_insight():
    fen = "4k3/8/8/8/8/8/8/4K2R w - - 0 1"
    board = chess.Board(fen)
    move = MoveAnalysis(
        1,
        0,
        "Rh8+",
        board.parse_san("Rh8+").uci(),
        fen,
        classification="Best",
        eval_before_cp=500,
        eval_after_cp=550,
        win_chance_before=0.9,
        win_chance_after=0.92,
    )
    return build_move_insight([move], 0, metadata=METADATA)


def _sound_insight(classification: str = "Best"):
    move = MoveAnalysis(
        1,
        0,
        "e4",
        "e2e4",
        STARTING_FEN,
        classification=classification,
        eval_before_cp=20,
        eval_after_cp=25,
        win_chance_before=0.52,
        win_chance_after=0.53,
    )
    return build_move_insight([move], 0, metadata=METADATA)


def _missed_mate_insight():
    fen = "7k/6pp/8/8/8/8/8/R6K w - - 0 1"
    board = chess.Board(fen)
    played = MoveAnalysis(
        1,
        0,
        "Ra2",
        board.parse_san("Ra2").uci(),
        fen,
        classification="Blunder",
        eval_before_mate=1,
        win_chance_before=1.0,
        win_chance_after=0.5,
        best_move="a1a8",
    )
    return build_move_insight([played], 0, metadata=METADATA)


def _case(name: str, insight) -> dict:
    plan = build_explanation_plan(insight)
    return {
        "name": name,
        "numbered_san": insight.numbered_san,
        "classification": insight.classification,
        "best_move_san": insight.best_move_san,
        "refutation_text": insight.refutation_text,
        "allowed_motifs": sorted(insight.allowed_motifs),
        "offline_text": format_move_insight_offline(insight),
        "plan_text": format_plan_offline(plan),
    }


def test_explanations_match_the_reviewed_golden():
    snapshot = {
        "cases": [
            _case("legal_mate_blunder", _legal_mate_insight()),
            _case(
                "legal_mate_sacrifice",
                _legal_mate_insight(
                    classification="Brilliant",
                    eval_after_cp=50,
                    win_chance_after=0.6,
                ),
            ),
            _case(
                "legal_mate_miss",
                _legal_mate_insight(
                    classification="Miss",
                    win_chance_before=0.79,
                    win_chance_after=0.52,
                ),
            ),
            _case(
                "book_move",
                _legal_mate_insight(classification="Book", is_book_move=True),
            ),
            _case(
                "legal_mate_great",
                _legal_mate_insight(classification="Great"),
            ),
            _case(
                "legal_mate_best_capture",
                _legal_mate_insight(classification="Best"),
            ),
            _case("check_move", _check_insight()),
            _case("great_quiet_move", _sound_insight("Great")),
            _case("sound_center_pawn", _sound_insight()),
            _case("missed_mate", _missed_mate_insight()),
        ]
    }

    assert_golden(snapshot, "explanation/cases.json")


def test_offline_explanation_is_deterministic():
    insight = _legal_mate_insight()

    assert format_move_insight_offline(insight) == format_move_insight_offline(insight)


def test_missed_mate_names_the_better_move():
    text = format_move_insight_offline(_missed_mate_insight())

    assert "forced mate" in text
    assert "Ra8#" in text


def test_sound_move_is_not_framed_as_a_problem():
    text = format_move_insight_offline(_sound_insight()).lower()

    assert "blunder" not in text
    assert "mistake" not in text
    assert "punish" not in text
