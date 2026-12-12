# SPDX-License-Identifier: GPL-3.0-only
"""Score and terminal handling for Explorer classification evaluations."""

from __future__ import annotations

import chess
import chess.engine

from src.workers.analysis.explorer_classifier_worker import (
    EvaluationRequest,
    _evaluation_from_infos,
    _serialize_infos,
    _terminal_evaluation,
)


def _request(fen=chess.STARTING_FEN, *, chess960=False):
    return EvaluationRequest(
        request_id=7,
        fen=fen,
        depth=12,
        time_limit=1.0,
        multi_pv=2,
        chess960=chess960,
        use_cache=False,
    )


def test_engine_infos_keep_white_and_multi_pv_perspectives():
    info = {
        "multipv": 1,
        "depth": 14,
        "score": chess.engine.PovScore(chess.engine.Cp(120), chess.WHITE),
        "pv": [chess.Move.from_uci("e2e4")],
        "pv_uci": ("e2e4",),
    }

    evaluation = _evaluation_from_infos(_request(), [info], cached=False)

    assert evaluation is not None
    assert evaluation.cp == 120
    assert evaluation.mate is None
    assert evaluation.best_move == "e2e4"
    assert evaluation.multi_pvs[0] == {"cp": 120, "mate": None}


def test_black_score_is_flipped_for_win_probability_only():
    board = chess.Board()
    board.push_uci("e2e4")
    info = {
        "multipv": 1,
        "depth": 14,
        "score": chess.engine.PovScore(chess.engine.Cp(120), chess.BLACK),
        "pv": [chess.Move.from_uci("e7e5")],
    }

    evaluation = _evaluation_from_infos(
        _request(board.fen()), [info], cached=False
    )

    assert evaluation is not None
    assert evaluation.cp == -120
    assert evaluation.multi_pvs[0] == {"cp": 120, "mate": None}


def test_cached_scores_use_the_saved_side_to_move_sign():
    board = chess.Board()
    board.push_uci("e2e4")
    cached = [{"cp": 100, "mate": None, "pv": ["e7e5"], "depth": 12}]

    evaluation = _evaluation_from_infos(
        _request(board.fen()), cached, cached=True
    )

    assert evaluation is not None
    assert evaluation.cp == -100
    assert evaluation.best_move == "e7e5"
    assert evaluation.multi_pvs[0] == {"cp": 100, "mate": None}


def test_checkmate_and_stalemate_are_terminal_evaluations():
    checkmate = _request("7k/6Q1/6K1/8/8/8/8/8 b - - 0 1")
    checkmate_eval = _terminal_evaluation(checkmate)

    assert checkmate_eval is not None
    assert checkmate_eval.mate == 1
    assert checkmate_eval.cp is None

    stalemate = _request("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    stalemate_eval = _terminal_evaluation(stalemate)

    assert stalemate_eval is not None
    assert stalemate_eval.cp == 0
    assert stalemate_eval.mate is None


def test_serialization_matches_the_analysis_cache_contract():
    info = {
        "multipv": 1,
        "depth": 14,
        "score": chess.engine.PovScore(chess.engine.Cp(30), chess.WHITE),
        "pv": [chess.Move.from_uci("e2e4")],
    }

    serialized = _serialize_infos([info], requested_depth=12)

    assert serialized == [{"cp": 30, "pv": ["e2e4"], "depth": 14}]
