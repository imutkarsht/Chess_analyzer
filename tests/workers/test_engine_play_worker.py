# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for EnginePlayWorker request fencing, scoring, and shutdown."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import chess
import chess.engine

from src.backend.play import preset_by_id
from src.workers.play.engine_play_worker import (
    EnginePlayReply,
    EnginePlayWorker,
    _extract_white_pov_score,
    _PlayRequest,
)


def test_extract_white_pov_score_handles_cp_mate_and_none():
    assert _extract_white_pov_score(None) == (None, None)
    assert _extract_white_pov_score({}) == (None, None)

    cp_score = chess.engine.PovScore(chess.engine.Cp(-120), chess.BLACK)
    assert _extract_white_pov_score({"score": cp_score}) == (120, None)

    mate_score = chess.engine.PovScore(chess.engine.Mate(3), chess.WHITE)
    assert _extract_white_pov_score({"score": mate_score}) == (None, 3)


def test_evaluate_request_returns_move_and_white_score(qapp):
    worker = EnginePlayWorker("stockfish")
    worker._running = True
    rid = worker.next_request_id()

    fake_engine = MagicMock()
    fake_engine.options = {
        "UCI_LimitStrength": SimpleNamespace(type="check"),
        "UCI_Elo": SimpleNamespace(type="spin", min=1320, max=3190),
        "Skill Level": SimpleNamespace(type="spin", min=0, max=20),
    }
    fake_engine.play.return_value = SimpleNamespace(
        move=chess.Move.from_uci("e7e5"),
        info={"score": chess.engine.PovScore(chess.engine.Cp(-35), chess.BLACK)},
    )
    worker._ensure_engine = lambda chess960: fake_engine

    req = _PlayRequest(
        request_id=rid,
        fen="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        chess960=False,
        strength=preset_by_id("club"),
    )
    reply = worker._evaluate_request(req)

    assert reply == EnginePlayReply(request_id=rid, uci="e7e5", score_cp=35, score_mate=None)
    fake_engine.configure.assert_called_once_with(
        {"UCI_LimitStrength": True, "UCI_Elo": 1500}
    )


def test_stale_request_is_dropped_after_cancel(qapp):
    worker = EnginePlayWorker("stockfish")
    worker._running = True
    old_rid = worker.next_request_id()
    worker.cancel()

    req = _PlayRequest(
        request_id=old_rid,
        fen=chess.STARTING_FEN,
        chess960=False,
        strength=preset_by_id("club"),
    )
    assert worker._evaluate_request(req) is None


def test_stop_disposes_engine_without_terminating(qapp):
    worker = EnginePlayWorker("stockfish")
    fake_engine = MagicMock()
    worker._engine = fake_engine
    worker._running = True

    worker.stop(wait=False)
    worker._dispose_engine()

    assert worker._running is False
    fake_engine.quit.assert_called_once()
