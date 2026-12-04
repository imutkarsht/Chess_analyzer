# SPDX-License-Identifier: GPL-3.0-only
"""Metrics worker signal and failure contracts."""

from __future__ import annotations

from src.workers.metrics import InsightWorker, StatsWorker


class StubInsightService:
    def __init__(self, reply: str = "Insights", error: Exception | None = None):
        self.reply = reply
        self.error = error

    def generate_coach_insights(self, _stats_text: str) -> str:
        if self.error is not None:
            raise self.error
        return self.reply


def test_insight_worker_emits_result_and_done(qapp):
    worker = InsightWorker(StubInsightService("A plan"), "stats")
    results, errors, done = [], [], []
    worker.finished.connect(results.append)
    worker.error.connect(errors.append)
    worker.done.connect(lambda: done.append(True))

    worker.run()

    assert results == ["A plan"]
    assert errors == []
    assert done == [True]


def test_insight_worker_emits_error_and_done(qapp):
    worker = InsightWorker(StubInsightService(error=RuntimeError("provider down")), "stats")
    results, errors, done = [], [], []
    worker.finished.connect(results.append)
    worker.error.connect(errors.append)
    worker.done.connect(lambda: done.append(True))

    worker.run()

    assert results == []
    assert errors == ["provider down"]
    assert done == [True]


def test_insight_worker_cancel_suppresses_result(qapp):
    worker = InsightWorker(StubInsightService("ignored"), "stats")
    results, errors, done = [], [], []
    worker.finished.connect(results.append)
    worker.error.connect(errors.append)
    worker.done.connect(lambda: done.append(True))

    worker.cancel()
    worker.run()

    assert results == []
    assert errors == []
    assert done == [True]


def test_stats_worker_failure_emits_empty_result_and_done(qapp):
    def fail():
        raise OSError("database closed")

    worker = StatsWorker(None, ["Alice"], loader=fail)
    results, done = [], []
    worker.finished.connect(results.append)
    worker.done.connect(lambda: done.append(True))

    worker.run()

    assert results == [{}]
    assert done == [True]
