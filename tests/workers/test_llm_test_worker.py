# SPDX-License-Identifier: GPL-3.0-only
"""LLM connection-test worker contract."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.workers.llm_test_worker import LLMProfileTestWorker, LLMTestWorker


def _openai_stub(error: Exception | None = None):
    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create)
            )

        def _create(self, **kwargs):
            if error is not None:
                raise error
            return SimpleNamespace()

    return FakeOpenAI


def test_connection_test_reports_success(qapp, monkeypatch):
    monkeypatch.setattr("openai.OpenAI", _openai_stub())
    worker = LLMTestWorker("key", "https://example.test/v1", "model")
    results = []
    worker.finished.connect(lambda ok, message: results.append((ok, message)))

    worker.run()

    assert results == [(True, "Connection successful")]


def test_connection_test_reports_failure(qapp, monkeypatch):
    monkeypatch.setattr("openai.OpenAI", _openai_stub(RuntimeError("bad key")))
    worker = LLMTestWorker("key", "https://example.test/v1", "model")
    results = []
    worker.finished.connect(lambda ok, message: results.append((ok, message)))

    worker.run()

    assert results == [(False, "bad key")]


def test_profile_test_emits_timing(qapp, monkeypatch):
    times = iter([100.0, 100.25])
    monkeypatch.setattr(
        "src.workers.llm_test_worker.time.perf_counter", lambda: next(times)
    )
    worker = LLMProfileTestWorker(
        {"name": "profile"},
        ("tuning",),
        lambda profile, tuning: (True, "short", f"{profile['name']}:{tuning[0]}"),
    )
    results = []
    worker.done.connect(lambda *args: results.append(args))

    worker.run()

    assert results == [(True, "short", "profile:tuning", pytest.approx(250.0))]
