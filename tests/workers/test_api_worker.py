# SPDX-License-Identifier: GPL-3.0-only
"""ApiWorker result, error, and cancellation contract."""

from __future__ import annotations

from src.workers.imports.api_worker import ApiWorker


def test_worker_emits_result(qapp):
    worker = ApiWorker(lambda value: value * 2, 21)
    completed, errors = [], []
    worker.completed.connect(completed.append)
    worker.error.connect(errors.append)

    worker.run()

    assert completed == [42]
    assert errors == []


def test_worker_emits_error(qapp):
    def fail():
        raise OSError("offline")

    worker = ApiWorker(fail)
    completed, errors = [], []
    worker.completed.connect(completed.append)
    worker.error.connect(errors.append)

    worker.run()

    assert completed == []
    assert errors == ["offline"]


def test_cancel_suppresses_result(qapp):
    worker = ApiWorker(lambda: "ignored")
    completed, errors = [], []
    worker.completed.connect(completed.append)
    worker.error.connect(errors.append)

    worker.cancel()
    worker.run()

    assert completed == []
    assert errors == []


def test_cancel_suppresses_error(qapp):
    def fail():
        raise OSError("offline")

    worker = ApiWorker(fail)
    completed, errors = [], []
    worker.completed.connect(completed.append)
    worker.error.connect(errors.append)

    worker.cancel()
    worker.run()

    assert completed == []
    assert errors == []
