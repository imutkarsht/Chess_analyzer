"""Keep background QThreads alive until they finish.

Workers are intentionally not parented to the widget that starts them: closing
a dialog or page while work is in flight must not destroy a running QThread.
"""

from __future__ import annotations

import inspect
import time

from PyQt6.QtCore import QThread

from src.utils.logger import logger

_RUNNING_WORKERS: set[QThread] = set()
_PROTECTED_WORKERS: set[QThread] = set()
_SHUTTING_DOWN = False


def register_worker(worker: QThread, *, protected: bool = False) -> None:
    _RUNNING_WORKERS.add(worker)
    if protected:
        _PROTECTED_WORKERS.add(worker)


def remove_worker(worker: QThread) -> None:
    already_removed = worker not in _RUNNING_WORKERS
    _RUNNING_WORKERS.discard(worker)
    _PROTECTED_WORKERS.discard(worker)
    if not already_removed:
        worker.deleteLater()


def is_shutting_down() -> bool:
    return _SHUTTING_DOWN


def _request_cooperative_stop(worker: QThread) -> None:
    """Ask a worker to stop via its supported cooperative protocol."""
    stop = getattr(worker, "stop", None)
    if callable(stop):
        try:
            params = inspect.signature(stop).parameters
        except (TypeError, ValueError):
            params = {}
        if "wait" in params:
            try:
                stop(wait=False)
            except Exception as exc:
                logger.debug("Worker %s stop(wait=False) failed: %s", worker, exc)
    else:
        for method_name in ("request_cancel", "cancel"):
            method = getattr(worker, method_name, None)
            if callable(method):
                try:
                    method()
                except Exception as exc:
                    logger.debug("Worker %s %s() failed: %s", worker, method_name, exc)
                break

    try:
        worker.requestInterruption()
    except Exception as exc:
        logger.debug("Worker %s requestInterruption() failed: %s", worker, exc)


def shutdown_all(
    timeout_ms: int = 5000,
    *,
    protected_timeout_ms: int = 30000,
) -> list[QThread]:
    """Cooperatively stop and wait for all registered background workers.

    Protected workers (e.g. backup, restore, database maintenance) are never
    cancelled and are given ``protected_timeout_ms`` to finish safely. Returns
    any workers that are still running after their deadline.
    """
    global _SHUTTING_DOWN
    _SHUTTING_DOWN = True

    workers = list(_RUNNING_WORKERS)
    if not workers:
        return []

    # Phase 1: signal every interruptible worker to stop without blocking.
    for worker in workers:
        if worker in _PROTECTED_WORKERS:
            continue
        _request_cooperative_stop(worker)

    # Phase 2: wait for each worker using a shared deadline per class.
    now = time.monotonic()
    normal_deadline = now + max(0, timeout_ms) / 1000.0
    protected_deadline = now + max(0, protected_timeout_ms) / 1000.0

    still_running: list[QThread] = []
    for worker in workers:
        if not worker.isRunning():
            remove_worker(worker)
            continue

        deadline = (
            protected_deadline if worker in _PROTECTED_WORKERS else normal_deadline
        )
        remaining_ms = max(0, int((deadline - time.monotonic()) * 1000))
        finished = worker.wait(remaining_ms)
        if finished or not worker.isRunning():
            remove_worker(worker)
        else:
            still_running.append(worker)
            logger.warning(
                "Worker %s did not finish before shutdown timeout (%s)",
                type(worker).__name__,
                "protected" if worker in _PROTECTED_WORKERS else "interruptible",
            )

    return still_running
