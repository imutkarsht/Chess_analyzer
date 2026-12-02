# SPDX-License-Identifier: GPL-3.0-only
"""Guided tour orchestration on MainWindow."""

from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from src.backend.storage.game_query import GameQuery
from src.config.tour.registry import (
    FIRST_ANALYSIS_JOURNEY_ID,
    METRICS_DRILLDOWN_TOUR_ID,
    WHATS_NEW_TOUR_ID,
    Tour,
)
from src.config.tour.state import should_autostart
from src.constants import PAGE_HISTORY, PAGE_METRICS
from src.gui.components import OverlayManager, ToastManager
from src.gui.tour import anchors
from src.gui.tour.journey import FirstAnalysisJourneyController


class TourMixin:
    """Connects TourManager and TourOverlay to MainWindow lifecycle and overlays."""

    def _init_tour_hooks(self) -> None:
        self._tour_autostart_timer = QTimer(self)
        self._tour_autostart_timer.setSingleShot(True)
        self._tour_autostart_timer.timeout.connect(self._on_tour_autostart_timeout)
        self._pending_autostart: tuple[int, bool, bool] | None = None
        self._initial_tour_shown = False
        self._tour_paused_by_overlay = False
        self._whats_new_origin_page: int | None = None
        self._whats_new_manual_nav = False

        self._journey_controller = FirstAnalysisJourneyController(
            self, self.tour_manager, self.tour_overlay
        )
        self.tour_manager.started.connect(self._on_tour_started)
        self.tour_manager.finished.connect(self._on_tour_finished)
        self.tour_manager.tour_paused.connect(self._on_tour_paused)
        OverlayManager.for_window(self).stack_changed.connect(
            self._on_overlay_stack_changed
        )

    def _shutdown_tour(self) -> None:
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is not None:
            manager.shutdown()

    def _has_open_overlay(self) -> bool:
        overlay_manager = getattr(self, "_overlay_manager", None)
        return bool(
            overlay_manager is not None
            and not sip.isdeleted(overlay_manager)
            and overlay_manager.is_open
        )

    def _can_show_tour(self, *, allow_load_overlay: bool = False) -> bool:
        if sip.isdeleted(self) or not self.isVisible():
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        if self._has_open_overlay():
            return allow_load_overlay and anchors._active_load_panel(self) is not None
        return True

    def _has_metrics_drilldown(self) -> bool:
        mv = getattr(self, "metrics_view", None)
        stacked = getattr(mv, "stacked_widget", None) if mv is not None else None
        return stacked is not None and stacked.currentIndex() == 1

    def _is_metrics_drilldown_active(self) -> bool:
        return (
            self.stack.currentIndex() == PAGE_METRICS
            and self._has_metrics_drilldown()
        )

    def _on_window_shown_for_tour(self) -> None:
        if self._initial_tour_shown:
            return
        self._initial_tour_shown = True
        self._schedule_tour_autostart(
            self.stack.currentIndex(), delay_ms=600, initial_launch=True
        )

    def _on_tour_page_changed(
        self, page_index: int, *, user_initiated: bool = False
    ) -> None:
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is None:
            return
        if (
            user_initiated
            and manager.active
            and manager.current_tour is not None
            and manager.current_tour.id == WHATS_NEW_TOUR_ID
        ):
            self._whats_new_manual_nav = True
        manager.on_page_changed(page_index)
        if not manager.active:
            self._tour_paused_by_overlay = False
        if user_initiated:
            self._schedule_tour_autostart(page_index)

    def _on_drill_down_opened(self) -> None:
        """Stop the dashboard tour and auto-start drill-down on first inspection."""
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is not None and manager.active:
            current = manager.current_tour
            if (
                current is not None
                and current.kind == "page"
                and current.id != METRICS_DRILLDOWN_TOUR_ID
            ):
                manager.stop_silently()
        self._schedule_tour_autostart(PAGE_METRICS, drilldown=True)

    def _on_drill_down_closed(self) -> None:
        """Stop the drill-down tour when returning to the metrics dashboard."""
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is not None and manager.active:
            current = manager.current_tour
            if current is not None and current.id == METRICS_DRILLDOWN_TOUR_ID:
                manager.stop_silently()

    def _schedule_tour_autostart(
        self,
        page_index: int,
        *,
        drilldown: bool = False,
        delay_ms: int = 400,
        initial_launch: bool = False,
    ) -> None:
        if getattr(self, "tour_manager", None) is not None and self.tour_manager.active:
            return
        self._pending_autostart = (page_index, drilldown, initial_launch)
        self._tour_autostart_timer.start(delay_ms)

    def _on_metrics_dashboard_ready(self) -> None:
        if (
            self.stack.currentIndex() == PAGE_METRICS
            and not self._has_metrics_drilldown()
        ):
            self._schedule_tour_autostart(PAGE_METRICS, drilldown=False, delay_ms=150)

    def _on_history_loaded_for_tour(self) -> None:
        if self.stack.currentIndex() == PAGE_HISTORY:
            self._schedule_tour_autostart(PAGE_HISTORY, delay_ms=150)

    def _cancel_pending_autostart(self) -> None:
        self._pending_autostart = None
        timer = getattr(self, "_tour_autostart_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()

    def _maybe_seed_fresh_version_baseline(self) -> None:
        state = self.tour_manager.state
        if state.last_seen_app_version:
            return
        if state.completed or state.dismissed:
            self.tour_manager.ensure_version_baseline()
            return
        hm = getattr(self, "history_manager", None)
        if hm is not None and hm.count_games(GameQuery()) > 0:
            return
        self.tour_manager.ensure_version_baseline()

    def _should_autostart_journey(self) -> bool:
        if getattr(self, "current_game", None) is not None:
            return False
        journey = self.tour_registry.get(FIRST_ANALYSIS_JOURNEY_ID)
        if journey is None or not should_autostart(journey, self.tour_manager.state):
            return False
        hm = getattr(self, "history_manager", None)
        return not (
            hm is not None and hm.count_games(GameQuery(analysis_status="analyzed")) > 0
        )

    def _on_tour_autostart_timeout(self) -> None:
        target = self._pending_autostart
        self._pending_autostart = None
        if target is None or not self._can_show_tour():
            return
        if self.tour_manager.active:
            return

        page_index, drilldown, initial_launch = target
        if initial_launch:
            self._maybe_seed_fresh_version_baseline()
            if (
                self.tour_manager.has_unseen_whats_new()
                and self.tour_manager.start_whats_new(force=False)
            ):
                return
            if (
                self._should_autostart_journey()
                and self.tour_manager.start_tour(
                    FIRST_ANALYSIS_JOURNEY_ID, force=False
                )
            ):
                return

        if self.stack.currentIndex() != page_index:
            return
        if (
            page_index == PAGE_METRICS
            and self._is_metrics_drilldown_active() != drilldown
        ):
            return
        tour = self.tour_registry.page_tour(page_index, drilldown=drilldown)
        if tour is None:
            return
        if tour.ready is not None and not tour.ready(self):
            return
        if not self.tour_manager.has_visible_unseen_steps(
            page_index, self, drilldown=drilldown
        ):
            return
        self.tour_manager.start_page_tour(
            page_index, drilldown=drilldown, force=False
        )

    def _on_overlay_stack_changed(self, is_open: bool) -> None:
        manager = getattr(self, "tour_manager", None)
        if manager is None:
            return
        if (
            manager.active
            and manager.current_tour is not None
            and manager.current_tour.id == FIRST_ANALYSIS_JOURNEY_ID
            and anchors._active_load_panel(self) is not None
        ):
            return
        if is_open:
            self._cancel_pending_autostart()
            if manager.active and not manager.paused:
                self._tour_paused_by_overlay = True
                manager.pause("Tour paused while dialog is open.")
            return
        if self._tour_paused_by_overlay:
            QTimer.singleShot(0, self._resume_tour_after_overlay)

    def _resume_tour_after_overlay(self) -> None:
        if not self._tour_paused_by_overlay:
            return
        allow_load = (
            self.tour_manager.current_tour is not None
            and self.tour_manager.current_tour.id == FIRST_ANALYSIS_JOURNEY_ID
        )
        if not self._can_show_tour(allow_load_overlay=allow_load):
            return
        self._tour_paused_by_overlay = False
        manager = getattr(self, "tour_manager", None)
        if manager is not None and manager.active and manager.paused:
            manager.resume()

    def _on_tour_started(self, tour: Tour) -> None:
        if tour.id == WHATS_NEW_TOUR_ID:
            self._whats_new_origin_page = self.stack.currentIndex()
            self._whats_new_manual_nav = False
        self._prepare_page_for_tour(tour)

    def _on_tour_finished(self, tour_id: str, outcome: str) -> None:
        if tour_id == WHATS_NEW_TOUR_ID:
            origin = self._whats_new_origin_page
            manual = self._whats_new_manual_nav
            self._whats_new_origin_page = None
            self._whats_new_manual_nav = False
            if (
                origin is not None
                and not manual
                and outcome in {"completed", "skipped", "dismissed"}
                and self.stack.currentIndex() != origin
            ):
                self.sidebar.set_active(origin)
                self._do_switch_page(origin, user_initiated=False)

    def _on_tour_paused(self, message: str) -> None:
        if not self._tour_paused_by_overlay and message and hasattr(self, "_set_status"):
            self._set_status(message, "info")

    def _prepare_page_for_tour(self, tour: Tour) -> None:
        if (
            tour.page_index is not None
            and self.stack.currentIndex() != tour.page_index
        ):
            self.sidebar.set_active(tour.page_index)
            self._do_switch_page(tour.page_index, user_initiated=False)

    def start_tour(self) -> bool:
        """Ctrl+T: replay the guided tour for the current page or drill-down."""
        if not self._can_show_tour():
            return False
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is None:
            return False
        if manager.active and manager.paused and not self._tour_paused_by_overlay:
            manager.stop_silently()
        return manager.start_page_tour(
            self.stack.currentIndex(),
            drilldown=self._is_metrics_drilldown_active(),
            force=True,
        )

    def replay_tour(self, tour_id: str) -> bool:
        """Replay a tour by ID, queueing when another tour is active."""
        if not self._can_show_tour():
            return False
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        registry = getattr(self, "tour_registry", None)
        if manager is None or registry is None:
            return False
        tour = registry.get(tour_id)
        if tour is None:
            return False
        if manager.active and manager.paused and not self._tour_paused_by_overlay:
            manager.stop_silently()
        if tour.id == WHATS_NEW_TOUR_ID:
            return manager.start_whats_new(force=True)
        if (
            not manager.active
            and tour.id == METRICS_DRILLDOWN_TOUR_ID
            and not self._has_metrics_drilldown()
        ):
            ToastManager.info(
                self,
                "Open a drill-down card on the Performance dashboard first, then press Ctrl+T.",
            )
            return False
        return manager.start_tour(tour.id, force=True)
