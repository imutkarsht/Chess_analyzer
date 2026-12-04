# SPDX-License-Identifier: GPL-3.0-only
"""AnalysisWorker signal and cancellation contract."""

from __future__ import annotations

from src.workers.analysis.analysis_worker import AnalysisWorker
from tests.support.factories import make_game


class StubAnalyzer:
    def __init__(self, behaviour: str = "success") -> None:
        self.behaviour = behaviour
        self.calls: list[tuple[str, bool]] = []
        self.cancelled = False

    def analyze_game(self, game, callback=None, cancel_token=None, resume=True):
        self.calls.append((game.game_id, resume))
        callback(1, 2, {"index": 0, "classification": "Best"})
        if self.behaviour == "cancel_token":
            cancel_token.set()
        elif self.behaviour == "raise_after_cancel":
            cancel_token.set()
            raise RuntimeError("engine stopped")
        elif self.behaviour == "raise":
            raise RuntimeError("engine failed")
        callback(2, 2)

    def cancel(self) -> None:
        self.cancelled = True


def test_worker_emits_progress_moves_and_finished(qapp):
    analyzer = StubAnalyzer()
    worker = AnalysisWorker(analyzer, make_game(game_id="g1"), resume=False)
    progress, moves, finished, cancelled, errors = [], [], [], [], []
    worker.progress.connect(lambda current, total: progress.append((current, total)))
    worker.move_analyzed.connect(lambda index, data: moves.append((index, data)))
    worker.finished.connect(finished.append)
    worker.cancelled.connect(cancelled.append)
    worker.error.connect(errors.append)

    worker.run()

    assert analyzer.calls == [("g1", False)]
    assert progress == [(1, 2), (2, 2)]
    assert moves == [(0, {"index": 0, "classification": "Best"})]
    assert [game.game_id for game in finished] == ["g1"]
    assert cancelled == []
    assert errors == []


def test_worker_emits_cancelled_when_token_is_set(qapp):
    analyzer = StubAnalyzer(behaviour="cancel_token")
    worker = AnalysisWorker(analyzer, make_game(game_id="g2"))
    finished, cancelled, errors = [], [], []
    worker.finished.connect(finished.append)
    worker.cancelled.connect(cancelled.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert [game.game_id for game in cancelled] == ["g2"]
    assert errors == []


def test_worker_emits_error_on_failure(qapp):
    analyzer = StubAnalyzer(behaviour="raise")
    worker = AnalysisWorker(analyzer, make_game(game_id="g3"))
    finished, cancelled, errors = [], [], []
    worker.finished.connect(finished.append)
    worker.cancelled.connect(cancelled.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert cancelled == []
    assert errors == ["engine failed"]


def test_worker_treats_failure_after_cancel_as_cancelled(qapp):
    analyzer = StubAnalyzer(behaviour="raise_after_cancel")
    worker = AnalysisWorker(analyzer, make_game(game_id="g4"))
    finished, cancelled, errors = [], [], []
    worker.finished.connect(finished.append)
    worker.cancelled.connect(cancelled.append)
    worker.error.connect(errors.append)

    worker.run()

    assert finished == []
    assert [game.game_id for game in cancelled] == ["g4"]
    assert errors == []


def test_cancel_sets_token_and_cancels_analyzer(qapp):
    analyzer = StubAnalyzer()
    worker = AnalysisWorker(analyzer, make_game(game_id="g5"))

    worker.cancel()

    assert worker._cancel_token.is_set()
    assert analyzer.cancelled is True
