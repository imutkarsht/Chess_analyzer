# SPDX-License-Identifier: GPL-3.0-only
"""Deterministic tests for the Explorer's background move classifier."""

from __future__ import annotations

import chess
from PyQt6.QtCore import QObject, pyqtSignal

from src.gui.views.explorer.classifier import ExplorerClassifier
from src.workers.analysis.explorer_classifier_worker import PositionEvaluation
from tests.support.fakes import make_config


class _FakeEvaluator(QObject):
    evaluated = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.requests = []
        self.cancelled = 0
        self.stopped = False
        self.engine_paths = []

    def request(self, request):
        self.requests.append(request)

    def cancel(self):
        self.cancelled += 1

    def set_engine_path(self, path):
        self.engine_paths.append(path)

    def stop(self, *, wait=True):
        self.stopped = True

    def reply(
        self,
        *,
        cp=0,
        mate=None,
        best_move=None,
        depth=12,
        multi_pvs=None,
    ):
        request = self.requests[-1]
        if multi_pvs is None:
            multi_pvs = (
                {"cp": cp, "mate": mate},
                {"cp": cp, "mate": mate},
            )
        self.evaluated.emit(
            PositionEvaluation(
                request_id=request.request_id,
                fen=request.fen,
                depth=depth,
                cp=cp,
                mate=mate,
                best_move=best_move,
                multi_pvs=tuple(multi_pvs),
            )
        )


def _config():
    return make_config(
        analysis_depth=12,
        time_per_move=1.0,
        multi_pv=2,
        use_cache=False,
    )


def _classifier(*, book_check=None):
    evaluator = _FakeEvaluator()
    classifier = ExplorerClassifier(
        "stockfish",
        _config(),
        book_check=book_check,
        evaluator=evaluator,
    )
    return classifier, evaluator


def _history(uci_moves, start_fen=chess.STARTING_FEN):
    board = chess.Board(start_fen)
    history = []
    for uci in uci_moves:
        move = chess.Move.from_uci(uci)
        fen_before = board.fen()
        san = board.san(move)
        board.push(move)
        history.append((move, fen_before, board.fen(), san))
    return history


def _labels(classifier):
    labels = []
    classifier.classified.connect(lambda index, label: labels.append((index, label)))
    return labels


def _pending(classifier):
    events = []
    classifier.pending_changed.connect(
        lambda index, pending: events.append((index, pending))
    )
    return events


def test_backlog_classifies_all_moves_without_moving_the_board(qapp):
    history = _history(["e2e4", "e7e5"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None, None], False)

    assert len(evaluator.requests) == 1
    assert evaluator.requests[0].fen == history[0][1]
    evaluator.reply(cp=20, best_move=history[0][0].uci())

    assert len(evaluator.requests) == 2
    assert evaluator.requests[1].fen == history[0][2]
    evaluator.reply(cp=10, best_move=history[1][0].uci())

    # The after-position of move 0 is the before-position of move 1, so the
    # classifier only evaluates three positions for two moves.
    assert len(evaluator.requests) == 3
    assert evaluator.requests[2].fen == history[1][2]
    evaluator.reply(cp=0)

    assert [index for index, _label in labels] == [0, 1]
    assert history[0][1] == chess.STARTING_FEN


def test_pending_label_is_retried_instead_of_skipped(qapp):
    history = _history(["e2e4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, ["Pending"], False)

    assert len(evaluator.requests) == 1
    evaluator.reply(cp=20, best_move=history[0][0].uci())
    evaluator.reply(cp=10)

    assert labels and labels[0][0] == 0
    assert labels[0][1] != "Pending"


def test_book_move_skips_engine_evaluation(qapp):
    history = _history(["e2e4", "e7e5"])
    classifier, evaluator = _classifier(
        book_check=lambda _fen, uci, _safe: uci == "e2e4"
    )
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None, None], False)

    assert labels == [(0, "Book")]
    assert evaluator.requests[0].fen == history[1][1]


def test_checkmate_is_classified_without_an_evaluation(qapp):
    history = _history(["f2f3", "e7e5", "g2g4", "d8h4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, ["Best", "Best", "Best", None], False)

    assert labels == [(3, "Best")]
    assert evaluator.requests == []


def test_toggle_off_clears_pending_and_queue_but_keeps_labels(qapp):
    history = _history(["e2e4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)
    pending = _pending(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None], False)
    assert pending == [(0, True)]

    classifier.set_enabled(False)

    assert pending[-1] == (0, False)
    assert labels == []
    assert evaluator.cancelled == 1


def test_pause_ignores_stale_results_and_resumes(qapp):
    history = _history(["e2e4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)
    pending = _pending(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None], False)
    stale = evaluator.requests[-1]

    classifier.pause()
    assert pending[-1] == (0, False)

    evaluator.evaluated.emit(
        PositionEvaluation(
            request_id=stale.request_id,
            fen=stale.fen,
            depth=12,
            cp=20,
            mate=None,
            best_move=None,
            multi_pvs=({"cp": 20, "mate": None},),
        )
    )
    assert labels == []

    classifier.resume()
    assert len(evaluator.requests) == 2
    evaluator.reply(cp=20, best_move=history[0][0].uci())
    evaluator.reply(cp=10)
    assert labels[0][0] == 0


def test_new_generation_ignores_old_evaluation_results(qapp):
    first = _history(["e2e4"])
    second = _history(["d2d4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(first, [None], False)
    old_request = evaluator.requests[-1]

    classifier.enqueue_all(second, [None], False)
    evaluator.evaluated.emit(
        PositionEvaluation(
            request_id=old_request.request_id,
            fen=old_request.fen,
            depth=12,
            cp=20,
            mate=None,
            best_move=None,
            multi_pvs=({"cp": 20, "mate": None},),
        )
    )
    assert labels == []

    evaluator.reply(cp=20, best_move=second[0][0].uci())
    evaluator.reply(cp=10)
    assert labels and labels[0][0] == 0


def test_truncate_cancels_future_move_and_clears_pending(qapp):
    history = _history(["e2e4", "e7e5"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)
    pending = _pending(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None, None], False)
    assert pending[-1] == (0, True)

    classifier.truncate(-1)

    assert pending[-1] == (0, False)
    evaluator.reply(cp=20, best_move=history[0][0].uci())
    assert labels == []


def test_black_improvement_is_not_treated_as_a_loss(qapp):
    history = _history(["e2e4", "e7e5"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, ["Best", None], False)

    # White is better before Black's move and Black turns the tables, so
    # Black's win-probability loss is zero, not "-100 centipawns lost".
    evaluator.reply(cp=50, best_move="g8f6")
    evaluator.reply(cp=-100)

    assert labels == [(1, "Excellent")]


def test_error_clears_pending_and_queue(qapp):
    history = _history(["e2e4"])
    classifier, evaluator = _classifier()
    pending = _pending(classifier)
    errors = []
    classifier.error.connect(errors.append)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None], False)
    evaluator.failed.emit("engine died")

    assert pending[-1] == (0, False)
    assert errors
    assert "engine died" in errors[0]


def test_enqueue_move_keeps_the_backlog_and_pending_state(qapp):
    history = _history(["e2e4", "e7e5", "g1f3"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)
    pending = _pending(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history[:1], [None], False)
    assert pending == [(0, True)]

    classifier.enqueue_move(
        2,
        history[2][0],
        history[2][1],
        history[2][2],
        history[2][3],
        prev_uci=history[1][0].uci(),
        chess960=False,
    )
    assert pending == [(0, True)]

    evaluator.reply(cp=20, best_move=history[0][0].uci())
    evaluator.reply(cp=10)

    assert labels[0][0] == 0
    assert pending[-1] == (2, True)


def test_engine_path_change_is_forwarded_and_cache_is_dropped(qapp):
    history = _history(["e2e4"])
    classifier, evaluator = _classifier()
    labels = _labels(classifier)

    classifier.set_enabled(True)
    classifier.enqueue_all(history, [None], False)
    evaluator.reply(cp=20, best_move=history[0][0].uci())
    evaluator.reply(cp=10)
    assert labels and labels[0][0] == 0

    classifier.set_engine_path("/new/stockfish")
    assert evaluator.engine_paths == ["/new/stockfish"]


def test_shutdown_stops_the_evaluator(qapp):
    _classifier_instance, evaluator = _classifier()

    _classifier_instance.shutdown()

    assert evaluator.stopped is True
