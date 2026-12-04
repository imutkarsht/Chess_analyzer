# SPDX-License-Identifier: GPL-3.0-only
"""BulkGameImportWorker batching, skip, and failure contract."""

from __future__ import annotations

from src.workers.imports.game_import_worker import BulkGameImportWorker
from tests.support.factories import make_candidate


class StubHistory:
    def __init__(self, saved: int = 1, duplicates: int = 0) -> None:
        self.saved = saved
        self.duplicates = duplicates
        self.batches: list[list] = []

    def save_unanalyzed_games_bulk(self, batch):
        self.batches.append(list(batch))
        return self.saved, self.duplicates


def test_worker_parses_and_saves_candidates(qapp):
    history = StubHistory(saved=2)
    candidates = [
        make_candidate(candidate_id=1),
        make_candidate(candidate_id=2, in_history=True),
    ]
    worker = BulkGameImportWorker(candidates, history)
    progress, completed, failed = [], [], []
    worker.progress.connect(lambda done, total: progress.append((done, total)))
    worker.completed.connect(lambda inserted, skipped: completed.append((inserted, skipped)))
    worker.failed.connect(failed.append)

    worker.run()

    assert len(history.batches) == 1
    assert len(history.batches[0]) == 1
    assert progress == [(2, 2)]
    assert completed == [(2, 1)]
    assert failed == []


def test_worker_counts_parse_failures_as_skipped(qapp, monkeypatch):
    history = StubHistory(saved=0)
    worker = BulkGameImportWorker([make_candidate()], history)
    completed = []
    worker.completed.connect(lambda inserted, skipped: completed.append((inserted, skipped)))
    monkeypatch.setattr(
        "src.workers.imports.game_import_worker.PGNParser.parse_game_stub",
        lambda *_args: None,
    )

    worker.run()

    assert completed == [(0, 1)]
    assert history.batches == []


def test_worker_emits_failure_when_storage_raises(qapp):
    class FailingHistory:
        def save_unanalyzed_games_bulk(self, _batch):
            raise OSError("disk full")

    worker = BulkGameImportWorker([make_candidate()], FailingHistory())
    completed, failed = [], []
    worker.completed.connect(lambda *args: completed.append(args))
    worker.failed.connect(failed.append)

    worker.run()

    assert completed == []
    assert failed == ["disk full"]


def test_candidate_without_pgn_is_skipped(qapp):
    history = StubHistory(saved=0)
    worker = BulkGameImportWorker([make_candidate(pgn="")], history)
    completed = []
    worker.completed.connect(lambda inserted, skipped: completed.append((inserted, skipped)))

    worker.run()

    assert completed == [(0, 1)]
    assert history.batches == []
