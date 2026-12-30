# SPDX-License-Identifier: GPL-3.0-only
"""Tests for centralized background worker shutdown and registry safety."""

from __future__ import annotations

from src.gui.utils import worker_registry


class _FakeWorker:
    """Minimal QThread-compatible stub for testing worker_registry."""

    def __init__(
        self,
        *,
        running: bool = True,
        wait_result: bool = True,
        stop_style: str = "none",
    ):
        self._running = running
        self._wait_result = wait_result
        self._stop_style = stop_style
        self.events: list[str] = []
        self.deleted = 0

        if stop_style == "stop_wait":
            self.stop = self._stop_with_wait
        elif stop_style == "request_cancel":
            self.request_cancel = self._request_cancel
        elif stop_style == "cancel":
            self.cancel = self._cancel

    def _stop_with_wait(self, *, wait: bool = True) -> None:
        self.events.append(f"stop(wait={wait})")
        if self._wait_result:
            self._running = False

    def _request_cancel(self) -> None:
        self.events.append("request_cancel")
        if self._wait_result:
            self._running = False

    def _cancel(self) -> None:
        self.events.append("cancel")
        if self._wait_result:
            self._running = False

    def requestInterruption(self) -> None:
        self.events.append("requestInterruption")

    def isRunning(self) -> bool:
        return self._running

    def wait(self, timeout_ms: int) -> bool:
        self.events.append(f"wait({timeout_ms >= 0})")
        if self._wait_result:
            self._running = False
            return True
        return False

    def deleteLater(self) -> None:
        self.deleted += 1

    def terminate(self) -> None:  # pragma: no cover - must never be called
        raise AssertionError("worker_registry must never call terminate()")


def _clear_registry() -> None:
    worker_registry._RUNNING_WORKERS.clear()
    worker_registry._PROTECTED_WORKERS.clear()
    worker_registry._SHUTTING_DOWN = False


def test_remove_worker_is_idempotent():
    _clear_registry()
    worker = _FakeWorker()
    worker_registry.register_worker(worker)
    worker_registry.remove_worker(worker)
    worker_registry.remove_worker(worker)
    assert worker.deleted == 1


def test_shutdown_all_cooperatively_stops_all_protocols():
    _clear_registry()
    stop_worker = _FakeWorker(stop_style="stop_wait")
    request_worker = _FakeWorker(stop_style="request_cancel")
    cancel_worker = _FakeWorker(stop_style="cancel")

    for w in (stop_worker, request_worker, cancel_worker):
        worker_registry.register_worker(w)

    still_running = worker_registry.shutdown_all(timeout_ms=500)

    assert still_running == []
    assert worker_registry.is_shutting_down() is True
    assert "stop(wait=False)" in stop_worker.events
    assert "request_cancel" in request_worker.events
    assert "cancel" in cancel_worker.events
    for w in (stop_worker, request_worker, cancel_worker):
        assert "requestInterruption" in w.events
        assert w.deleted == 1


def test_shutdown_all_does_not_cancel_protected_workers():
    _clear_registry()
    protected = _FakeWorker(stop_style="cancel", wait_result=True)
    worker_registry.register_worker(protected, protected=True)

    still_running = worker_registry.shutdown_all(
        timeout_ms=100, protected_timeout_ms=500
    )

    assert still_running == []
    assert "cancel" not in protected.events
    assert "requestInterruption" not in protected.events
    assert protected.deleted == 1


def test_shutdown_all_returns_timed_out_workers_without_terminating():
    _clear_registry()
    stalled = _FakeWorker(stop_style="cancel", wait_result=False)
    worker_registry.register_worker(stalled)

    still_running = worker_registry.shutdown_all(timeout_ms=0)

    assert still_running == [stalled]
    assert stalled.deleted == 0
    _clear_registry()
