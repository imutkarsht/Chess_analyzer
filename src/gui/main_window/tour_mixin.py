# SPDX-License-Identifier: GPL-3.0-only
"""Guided tour orchestration on MainWindow."""

from __future__ import annotations

from PyQt6 import sip
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication

from src.config.tour.registry import METRICS_DRILLDOWN_TOUR_ID, Tour
from src.constants import PAGE_METRICS
from src.gui.components import OverlayManager, ToastManager


class TourMixin:
    """Connects TourManager and TourOverlay to MainWindow lifecycle and overlays."""

    def _init_tour_hooks(self) -> None:
        self._tour_autostart_timer = QTimer(self)
        self._tour_autostart_timer.setSingleShot(True)
        self._tour_autostart_timer.timeout.connect(self._on_tour_autostart_timeout)
        self._pending_autostart: tuple[int, bool] | None = None
        self._tour_autostarted_this_launch = False
        self._initial_tour_shown = False
        self._tour_paused_by_overlay = False

        self.tour_manager.started.connect(self._prepare_page_for_tour)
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

    def _can_show_tour(self) -> bool:
        if sip.isdeleted(self) or not self.isVisible():
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        return not self._has_open_overlay()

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
        self._schedule_tour_autostart(self.stack.currentIndex(), delay_ms=600)

    def _on_tour_page_changed(
        self, page_index: int, *, user_initiated: bool = False
    ) -> None:
        self._cancel_pending_autostart()
        manager = getattr(self, "tour_manager", None)
        if manager is None:
            return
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
            if current is not None and current.id != METRICS_DRILLDOWN_TOUR_ID:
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
    ) -> None:
        if self._tour_autostarted_this_launch:
            return
        self._pending_autostart = (page_index, drilldown)
        self._tour_autostart_timer.start(delay_ms)

    def _cancel_pending_autostart(self) -> None:
        self._pending_autostart = None
        timer = getattr(self, "_tour_autostart_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()

    def _on_tour_autostart_timeout(self) -> None:
        target = self._pending_autostart
        self._pending_autostart = None
        if target is None or not self._can_show_tour():
            return
        if self._tour_autostarted_this_launch or self.tour_manager.active:
            return
        page_index, drilldown = target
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
        if self.tour_manager.start_page_tour(
            page_index, drilldown=drilldown, force=False
        ):
            self._tour_autostarted_this_launch = True

    def _on_overlay_stack_changed(self, is_open: bool) -> None:
        manager = getattr(self, "tour_manager", None)
        if manager is None:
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
        if not self._can_show_tour():
            return
        self._tour_paused_by_overlay = False
        manager = getattr(self, "tour_manager", None)
        if manager is not None and manager.active and manager.paused:
            manager.resume()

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
