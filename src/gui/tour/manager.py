# SPDX-License-Identifier: GPL-3.0-only
"""Tour orchestration: one active tour, queueing, and persisted outcomes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from PyQt6.QtCore import QObject, pyqtSignal

from src.config.tour.registry import (
    WHATS_NEW_TOUR_ID,
    Tour,
    TourRegistry,
    TourStep,
)
from src.config.tour.state import (
    TourState,
    is_step_seen,
    migrate_state,
    record_completed,
    record_dismissed,
    record_page_steps_seen,
    record_whats_new_seen,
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
        self._all_active_ids: tuple[str, ...] = ()
        self._shown_step_ids: set[str] = set()
        self._force_current = False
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

    @property
    def state(self) -> TourState:
        return self._state

    def ensure_version_baseline(self) -> None:
        """Record the running app version on first install without showing What's New."""
        if not self._state.last_seen_app_version:
            self._state.last_seen_app_version = self._app_version
            self._write_state(self._state.to_dict())

    def has_unseen_whats_new(self) -> bool:
        return bool(
            self._registry.whats_new_steps(
                self._state.last_seen_app_version,
                self._app_version,
                self._state.seen_steps,
            )
        )

    def has_visible_unseen_steps(
        self, page_index: int, host: Any, *, drilldown: bool = False
    ) -> bool:
        """True when a page tour can show at least one unseen visible target."""
        tour = self._registry.page_tour(page_index, drilldown=drilldown)
        if tour is None or not should_autostart(tour, self._state):
            return False
        if tour.ready is not None and not tour.ready(host):
            return False
        active = self._registry.active_steps(tour, self._app_version)
        unseen = [
            step
            for step in active
            if not is_step_seen(step.id, tour.version, self._state)
        ]
        if not unseen:
            return False
        for step in unseen:
            if step.target is None:
                return True
            try:
                if step.target(host) is not None:
                    return True
            except Exception:
                continue
        return False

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

        active = self._registry.active_steps(tour, self._app_version)
        all_ids = tuple(step.id for step in active)
        steps = active
        if not force and tour.kind == "page":
            unseen = tuple(
                step
                for step in active
                if not is_step_seen(step.id, tour.version, self._state)
            )
            if not unseen:
                record_completed(tour, self._state)
                self._write_state(self._state.to_dict())
                return False
            steps = unseen
        return self._begin_tour(
            tour, steps, force=force, all_active_ids=all_ids
        )

    def start_whats_new(self, *, force: bool = False) -> bool:
        """Start the release What's New tour for unseen steps since the last version."""
        if self.active:
            if self._tour is not None and self._tour.id == WHATS_NEW_TOUR_ID:
                return False
            if not any(
                pending_id == WHATS_NEW_TOUR_ID for pending_id, _ in self._pending
            ):
                self._pending.append((WHATS_NEW_TOUR_ID, force))
            return False

        tour = self._registry.get(WHATS_NEW_TOUR_ID)
        if tour is None or self._overlay is None:
            return False

        selected = self._registry.whats_new_steps(
            self._state.last_seen_app_version,
            self._app_version,
            self._state.seen_steps,
            include_seen=force,
        )
        if not selected:
            if not force:
                record_whats_new_seen(self._state, self._app_version)
                self._write_state(self._state.to_dict())
            return False

        intro = TourStep(
            id="whats_new.intro",
            title=f"What's new in v{self._app_version}",
            body=(
                f"{len(selected)} quick highlight"
                f"{'' if len(selected) == 1 else 's'} since your previous "
                "version. We'll bring you right back when done."
            ),
            since=self._app_version,
        )
        return self._begin_tour(tour, (intro, *selected))

    def _begin_tour(
        self,
        tour: Tour,
        steps: tuple[TourStep, ...],
        *,
        force: bool = False,
        all_active_ids: tuple[str, ...] | None = None,
    ) -> bool:
        if not steps:
            self._record_outcome(tour, "completed")
            self.finished.emit(tour.id, "completed")
            self._drain_pending()
            return False

        self._tour = tour
        self._steps = steps
        self._all_active_ids = (
            all_active_ids
            if all_active_ids is not None
            else tuple(step.id for step in steps)
        )
        self._shown_step_ids = set()
        self._force_current = force
        self._index = -1
        self._paused = False
        self.started.emit(tour)

        if not self._present_from(0, +1):
            partial = (
                not force
                and tour.kind == "page"
                and len(steps) < len(self._all_active_ids)
            )
            self._complete("stopped" if partial else "completed")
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

    def jump_to(self, step_id: str) -> bool:
        """Jump directly to a step by ID inside the active tour."""
        if not self.active:
            return False
        for idx, step in enumerate(self._steps):
            if step.id == step_id:
                self._paused = False
                return self._present_from(idx, +1)
        return False

    def refresh_current_step(self) -> bool:
        """Re-present the active step (e.g., after dynamic target/copy updates)."""
        if not self.active or self._paused or not (0 <= self._index < len(self._steps)):
            return False
        return self._present_from(self._index, +1)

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
                self._shown_step_ids.add(step.id)
                self.step_changed.emit(self._tour, step, index, total)
                return True
            index += direction
        return False

    def _record_outcome(self, tour: Tour, outcome: str) -> None:
        if tour.kind == "whats_new":
            if outcome not in {"completed", "skipped", "dismissed"}:
                return
            step_ids = [
                step.id for step in self._steps if step.id != "whats_new.intro"
            ]
            record_whats_new_seen(self._state, self._app_version, step_ids)
            self._write_state(self._state.to_dict())
            return

        if tour.kind == "page" and outcome == "completed":
            if self._shown_step_ids:
                record_page_steps_seen(
                    tour, self._state, self._shown_step_ids, self._all_active_ids
                )
            else:
                record_completed(tour, self._state)
            self._write_state(self._state.to_dict())
            return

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
        self._all_active_ids = ()
        self._shown_step_ids = set()
        self._force_current = False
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
                if tour_id == WHATS_NEW_TOUR_ID:
                    if self.start_whats_new(force=force):
                        return
                elif self.start_tour(tour_id, force=force):
                    return
        finally:
            self._draining = False


__all__ = ["TourManager", "TourOverlayProtocol"]
