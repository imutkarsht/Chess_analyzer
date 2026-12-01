# SPDX-License-Identifier: GPL-3.0-only
"""Tour orchestration: one active tour, queueing, and persisted outcomes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from PyQt6.QtCore import QObject, pyqtSignal

from src.config.tour.registry import Tour, TourRegistry, TourStep
from src.config.tour.state import (
    TourState,
    migrate_state,
    record_completed,
    record_dismissed,
    should_autostart,
)
from src.constants import APP_VERSION

StateReader = Callable[[], dict[str, Any]]
StateWriter = Callable[[dict[str, Any]], None]


class TourOverlayProtocol(Protocol):
    """The presentation surface the manager drives."""

    def present(
        self, step: TourStep, tour: Tour, index: int, total: int
    ) -> bool: ...

    def hide_tour(self) -> None: ...


class TourManager(QObject):
    """Owns the single active tour and its persisted lifecycle.

    The manager is deliberately widget-free: the overlay resolves targets and
    reports whether a step can be shown. Missing targets are skipped forward.
    """

    started = pyqtSignal(object)
    step_changed = pyqtSignal(object, object, int, int)
    tour_paused = pyqtSignal(str)
    resumed = pyqtSignal()
    finished = pyqtSignal(str, str)

    def __init__(
        self,
        registry: TourRegistry,
        *,
        parent: QObject | None = None,
        state_reader: StateReader | None = None,
        state_writer: StateWriter | None = None,
        app_version: str = APP_VERSION,
    ) -> None:
        super().__init__(parent)
        self._registry = registry
        self._app_version = app_version
        self._read_state = state_reader or (lambda: {})
        self._write_state = state_writer or (lambda _state: None)
        self._state: TourState = migrate_state(self._read_state())[0]
        self._overlay: TourOverlayProtocol | None = None
        self._tour: Tour | None = None
        self._steps: tuple[TourStep, ...] = ()
        self._index = -1
        self._paused = False
        self._pending: list[tuple[str, bool]] = []
        self._draining = False

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------
    @property
    def active(self) -> bool:
        return self._tour is not None

    @property
    def paused(self) -> bool:
        return self._paused

    @property
    def current_tour(self) -> Tour | None:
        return self._tour

    @property
    def current_step(self) -> TourStep | None:
        if self._tour is None or not (0 <= self._index < len(self._steps)):
            return None
        return self._steps[self._index]

    @property
    def current_index(self) -> int:
        return self._index

    @property
    def total_steps(self) -> int:
        return len(self._steps)

    @property
    def pending(self) -> tuple[str, ...]:
        return tuple(tour_id for tour_id, _force in self._pending)

    def set_overlay(self, overlay: TourOverlayProtocol) -> None:
        self._overlay = overlay

    # ------------------------------------------------------------------
    # Starting and queueing
    # ------------------------------------------------------------------
    def start_tour(self, tour_id: str, *, force: bool = False) -> bool:
        """Start a tour, or queue it when another tour is active."""
        if self.active:
            if self._tour is not None and self._tour.id == tour_id:
                return False
            if not any(pending_id == tour_id for pending_id, _ in self._pending):
                self._pending.append((tour_id, force))
            return False

        tour = self._registry.get(tour_id)
        if tour is None or self._overlay is None:
            return False
        if not force and not should_autostart(tour, self._state):
            return False

        steps = self._registry.active_steps(tour, self._app_version)
        if not steps:
            self._record_outcome(tour, "completed")
            self.finished.emit(tour.id, "completed")
            self._drain_pending()
            return False

        self._tour = tour
        self._steps = steps
        self._index = -1
        self._paused = False
        self.started.emit(tour)

        if not self._present_from(0, +1):
            self._complete("completed")
            return False
        return True

    def start_page_tour(
        self,
        page_index: int,
        *,
        drilldown: bool = False,
        force: bool = False,
    ) -> bool:
        tour = self._registry.page_tour(page_index, drilldown=drilldown)
        if tour is None:
            return False
        return self.start_tour(tour.id, force=force)

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------
    def next(self) -> bool:
        if not self.active or self._paused:
            return False
        if self._index >= len(self._steps) - 1:
            self.finish()
            return False
        if not self._present_from(self._index + 1, +1):
            self.finish()
            return False
        return True

    def back(self) -> bool:
        if not self.active or self._paused or self._index <= 0:
            return False
        return self._present_from(self._index - 1, -1)

    def finish(self) -> None:
        self._complete("completed")

    def skip(self) -> None:
        self._complete("skipped")

    def dismiss(self) -> None:
        self._complete("dismissed")

    # ------------------------------------------------------------------
    # Pause / resume
    # ------------------------------------------------------------------
    def pause(self, message: str = "") -> None:
        if not self.active or self._paused:
            return
        self._paused = True
        if self._overlay is not None:
            self._overlay.hide_tour()
        self.tour_paused.emit(message)

    def resume(self) -> bool:
        if not self.active or not self._paused:
            return False
        self._paused = False
        if not self._present_from(self._index, +1):
            self._complete("dismissed")
            return False
        self.resumed.emit()
        return True

    def on_target_lost(self) -> None:
        self.pause("The highlighted control is no longer available.")

    def on_page_changed(self, page_index: int) -> None:
        tour = self._tour
        if tour is None or tour.page_index is None:
            return
        if tour.page_index != page_index:
            self.stop_silently()

    def stop_silently(self) -> None:
        self._complete("stopped", drain=False)

    def shutdown(self) -> None:
        self._pending.clear()
        if self.active:
            self._complete("dismissed", drain=False)
        elif self._overlay is not None:
            self._overlay.hide_tour()

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------
    def _present_from(self, start: int, direction: int) -> bool:
        if self._overlay is None or self._tour is None:
            return False
        total = len(self._steps)
        index = start
        while 0 <= index < total:
            step = self._steps[index]
            if self._overlay.present(step, self._tour, index, total):
                self._index = index
                self.step_changed.emit(self._tour, step, index, total)
                return True
            index += direction
        return False

    def _record_outcome(self, tour: Tour, outcome: str) -> None:
        if outcome == "completed":
            record_completed(tour, self._state)
        elif outcome in {"skipped", "dismissed"}:
            record_dismissed(tour, self._state)
        else:
            return
        self._write_state(self._state.to_dict())

    def _complete(self, outcome: str, *, drain: bool = True) -> None:
        tour = self._tour
        if tour is None:
            return

        self._record_outcome(tour, outcome)
        if self._overlay is not None:
            self._overlay.hide_tour()

        self._tour = None
        self._steps = ()
        self._index = -1
        self._paused = False
        self.finished.emit(tour.id, outcome)
        if drain:
            self._drain_pending()

    def _drain_pending(self) -> None:
        if self._draining:
            return
        self._draining = True
        try:
            while not self.active and self._pending:
                tour_id, force = self._pending.pop(0)
                if self.start_tour(tour_id, force=force):
                    return
        finally:
            self._draining = False


__all__ = ["TourManager", "TourOverlayProtocol"]
