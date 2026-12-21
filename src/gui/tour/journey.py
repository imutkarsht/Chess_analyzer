# SPDX-License-Identifier: GPL-3.0-only
"""Interactive branching coordinator for the first-analysis onboarding journey."""

from __future__ import annotations

from typing import Any

from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer

from src.backend.analysis.engine import resolve_engine_path
from src.config.tour.registry import FIRST_ANALYSIS_JOURNEY_ID, Tour, TourStep
from src.constants import PAGE_ANALYSIS, PAGE_EXPLORER
from src.gui.components import OverlayManager, ToastManager
from src.gui.tour import anchors
from src.gui.tour.manager import TourManager
from src.gui.tour.overlay import TourOverlay
from src.i18n import tr
from src.utils.sound_events import GAME_START_SOUND

_PRE_ANALYSIS_STEPS = frozenset(
    {
        "journey.welcome",
        "journey.load_entry",
        "journey.load_overview",
        "journey.fetch_online",
        "journey.import_pick",
        "journey.import_actions",
        "journey.history_open",
    }
)
_LOAD_POPUP_STEPS = frozenset({"journey.load_overview", "journey.fetch_online"})
_IMPORT_STEPS = frozenset({"journey.import_pick", "journey.import_actions"})


class FirstAnalysisJourneyController(QObject):
    """Connects live app signals to ``journey.first_analysis`` without blocking."""

    def __init__(
        self,
        host: Any,
        manager: TourManager,
        overlay: TourOverlay,
    ) -> None:
        super().__init__(host)
        self._host = host
        self._manager = manager
        self._overlay = overlay
        self._wired_app = False
        self._fetch_panel: Any = None
        self._paused_for_analysis = False
        self._last_step_id: str | None = None
        self._pending_history_open = False

        manager.started.connect(self._on_tour_started)
        manager.step_changed.connect(self._on_step_changed)
        manager.finished.connect(self._on_tour_finished)

    @property
    def active(self) -> bool:
        tour = self._manager.current_tour
        return tour is not None and tour.id == FIRST_ANALYSIS_JOURNEY_ID

    # ------------------------------------------------------------------
    # Tour lifecycle
    # ------------------------------------------------------------------
    def _on_tour_started(self, tour: Tour) -> None:
        if tour.id != FIRST_ANALYSIS_JOURNEY_ID:
            self._unwire_app()
            return
        # The tour is the one moment a game genuinely "begins" in the app.
        self._host.resource_manager.play_sound(GAME_START_SOUND)
        self._paused_for_analysis = False
        self._last_step_id = None
        self._pending_history_open = False
        self._wire_app()

    def _on_step_changed(
        self, tour: Tour, step: TourStep, _index: int, _total: int
    ) -> None:
        if tour.id != FIRST_ANALYSIS_JOURNEY_ID:
            return
        entered_new_step = step.id != self._last_step_id
        self._last_step_id = step.id
        if step.id == "journey.fetch_online":
            self._attach_fetch_panel()
            if entered_new_step:
                self._apply_initial_username_hint()
        else:
            self._detach_fetch_panel()
            if (
                step.id not in _LOAD_POPUP_STEPS
                and anchors._active_load_panel(self._host) is not None
            ):
                OverlayManager.for_window(self._host).close_top()
        if step.id == "journey.analyze_game" and entered_new_step:
            cfg = getattr(self._host, "config_manager", None)
            if cfg is not None and resolve_engine_path(cfg) is None:
                self._overlay.set_step_override(
                    title=tr("tour.journey.stockfish_needed.title"),
                    body=tr("tour.journey.stockfish_needed.body"),
                    allow_next=True,
                )
                self._manager.refresh_current_step()

    def _on_tour_finished(self, tour_id: str, _outcome: str) -> None:
        if tour_id == FIRST_ANALYSIS_JOURNEY_ID:
            self._paused_for_analysis = False
            self._last_step_id = None
            self._pending_history_open = False
            self._detach_fetch_panel()
            self._unwire_app()

    # ------------------------------------------------------------------
    # App signal wiring (active only during the journey)
    # ------------------------------------------------------------------
    def _wire_app(self) -> None:
        if self._wired_app:
            return
        self._wired_app = True

        OverlayManager.for_window(self._host).stack_changed.connect(
            self._on_overlay_stack_changed
        )

        glc = getattr(self._host, "game_loading_controller", None)
        if glc is not None:
            glc.game_loaded.connect(self._on_game_loaded)

        hv = getattr(self._host, "history_view", None)
        if hv is not None:
            if hasattr(hv, "page_stack"):
                hv.page_stack.currentChanged.connect(self._on_history_page_changed)
            if hasattr(hv, "import_view"):
                hv.import_view.games_added.connect(self._on_import_games_added)
            if hasattr(hv, "history_loaded"):
                hv.history_loaded.connect(self._on_history_loaded)

        ac = getattr(self._host, "analysis_controller", None)
        if ac is not None:
            ac.analysis_started.connect(self._on_analysis_started)
            ac.analysis_completed.connect(self._on_analysis_completed)
            ac.analysis_cancelled.connect(self._on_analysis_stopped)
            ac.analysis_failed.connect(self._on_analysis_stopped)

        stack = getattr(self._host, "stack", None)
        if stack is not None and hasattr(stack, "currentChanged"):
            stack.currentChanged.connect(self._on_stack_changed)

    def _unwire_app(self) -> None:
        if not self._wired_app:
            return
        self._wired_app = False

        signals = [
            (
                OverlayManager.for_window(self._host).stack_changed,
                self._on_overlay_stack_changed,
            )
        ]
        glc = getattr(self._host, "game_loading_controller", None)
        if glc is not None:
            signals.append((glc.game_loaded, self._on_game_loaded))

        hv = getattr(self._host, "history_view", None)
        if hv is not None:
            if hasattr(hv, "page_stack"):
                signals.append(
                    (hv.page_stack.currentChanged, self._on_history_page_changed)
                )
            if hasattr(hv, "import_view"):
                signals.append(
                    (hv.import_view.games_added, self._on_import_games_added)
                )
            if hasattr(hv, "history_loaded"):
                signals.append((hv.history_loaded, self._on_history_loaded))

        ac = getattr(self._host, "analysis_controller", None)
        if ac is not None:
            signals.extend(
                [
                    (ac.analysis_started, self._on_analysis_started),
                    (ac.analysis_completed, self._on_analysis_completed),
                    (ac.analysis_cancelled, self._on_analysis_stopped),
                    (ac.analysis_failed, self._on_analysis_stopped),
                ]
            )

        stack = getattr(self._host, "stack", None)
        if stack is not None and hasattr(stack, "currentChanged"):
            signals.append((stack.currentChanged, self._on_stack_changed))

        for sig, slot in signals:
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass

    # ------------------------------------------------------------------
    # Load Game overlay & OnlineFetchPanel hooks
    # ------------------------------------------------------------------
    def _on_overlay_stack_changed(self, is_open: bool) -> None:
        if not self.active:
            return
        step = self._manager.current_step
        if step is None:
            return

        if is_open:
            panel = anchors._active_load_panel(self._host)
            if panel is not None and step.id in {"journey.welcome", "journey.load_entry"}:
                QTimer.singleShot(0, self._advance_into_load_popup)
            elif panel is not None and step.id == "journey.fetch_online":
                self._attach_fetch_panel()
            return

        self._detach_fetch_panel()
        if step.id in _LOAD_POPUP_STEPS:
            QTimer.singleShot(0, self._handle_load_popup_closed)

    def _advance_into_load_popup(self) -> None:
        if not self.active:
            return
        if anchors._active_load_panel(self._host) is None:
            return
        step = self._manager.current_step
        if step is not None and step.id in {"journey.welcome", "journey.load_entry"}:
            self._manager.jump_to("journey.load_overview")

    def _handle_load_popup_closed(self) -> None:
        if not self.active:
            return
        step = self._manager.current_step
        if step is None or step.id not in _LOAD_POPUP_STEPS:
            return
        if anchors._active_load_panel(self._host) is not None:
            return
        if getattr(self._host, "current_game", None) is not None:
            self._manager.jump_to("journey.analyze_game")
            return
        hv = getattr(self._host, "history_view", None)
        if (
            hv is not None
            and hasattr(hv, "page_stack")
            and hv.page_stack.currentWidget() is getattr(hv, "import_view", None)
        ):
            self._manager.jump_to("journey.import_pick")
            return
        self._manager.jump_to("journey.load_entry")

    def _fetch_signal_bindings(self) -> tuple[tuple[str, Any], ...]:
        return (
            ("fetch_validation_failed", self._on_fetch_validation_failed),
            ("fetch_empty", self._on_fetch_empty),
            ("fetch_failed", self._on_fetch_failed),
            ("form_restored", self._on_fetch_form_restored),
        )

    def _attach_fetch_panel(self) -> None:
        panel = anchors._active_load_panel(self._host)
        fetch = getattr(panel, "_online_fetch_panel", None) if panel is not None else None
        if fetch is self._fetch_panel:
            return
        self._detach_fetch_panel()
        if fetch is None:
            return
        self._fetch_panel = fetch
        for name, slot in self._fetch_signal_bindings():
            sig = getattr(fetch, name, None)
            if sig is not None:
                sig.connect(slot)

    def _detach_fetch_panel(self) -> None:
        fetch, self._fetch_panel = self._fetch_panel, None
        if fetch is None or sip.isdeleted(fetch):
            return
        for name, slot in self._fetch_signal_bindings():
            sig = getattr(fetch, name, None)
            if sig is not None:
                try:
                    sig.disconnect(slot)
                except (TypeError, RuntimeError):
                    pass

    def _apply_initial_username_hint(self) -> None:
        fetch = self._fetch_panel
        if fetch is None or sip.isdeleted(fetch):
            return
        username_input = getattr(fetch, "username_input", None)
        if username_input is not None and not username_input.text().strip():
            self._overlay.set_step_override(
                title=tr("tour.journey.username_hint.title"),
                body=tr("tour.journey.username_hint.body"),
            )
            self._manager.refresh_current_step()

    def _on_fetch_validation_failed(self, reason: str) -> None:
        if not self.active or reason != "empty_username":
            return
        self._overlay.set_step_override(
            title=tr("tour.journey.username_needed.title"),
            body=tr("tour.journey.username_needed.body"),
        )
        self._manager.refresh_current_step()

    def _on_fetch_empty(self) -> None:
        if not self.active:
            return
        self._overlay.set_step_override(
            title=tr("tour.journey.no_games.title"),
            body=tr("tour.journey.no_games.body"),
        )
        self._manager.refresh_current_step()

    def _on_fetch_failed(self, _message: str) -> None:
        if not self.active:
            return
        self._overlay.set_step_override(
            title=tr("tour.journey.fetch_failed.title"),
            body=tr("tour.journey.fetch_failed.body"),
        )
        self._manager.refresh_current_step()

    def _on_fetch_form_restored(self) -> None:
        if not self.active:
            return
        self._overlay.set_step_override(title=None, body=None)
        self._apply_initial_username_hint()
        self._manager.refresh_current_step()

    # ------------------------------------------------------------------
    # Import workspace, game load, and analysis gates
    # ------------------------------------------------------------------
    def _on_history_page_changed(self, _index: int) -> None:
        if not self.active:
            return
        hv = getattr(self._host, "history_view", None)
        if hv is None:
            return
        if (
            hv.page_stack.currentWidget() is getattr(hv, "import_view", None)
            and self._manager.current_step is not None
            and self._manager.current_step.id in _PRE_ANALYSIS_STEPS
        ):
            # Defer until GameLoadingController._open_import_batch's page switch
            # and OverlayManager teardown finish so the import table is visible.
            QTimer.singleShot(0, self._enter_import_workspace_step)

    def _enter_import_workspace_step(self) -> None:
        if not self.active:
            return
        hv = getattr(self._host, "history_view", None)
        if hv is None or hv.page_stack.currentWidget() is not getattr(
            hv, "import_view", None
        ):
            return
        step = self._manager.current_step
        if step is not None and step.id in _PRE_ANALYSIS_STEPS:
            self._manager.jump_to("journey.import_pick")

    def _on_import_games_added(self, inserted: int, _skipped: int) -> None:
        if not self.active or inserted <= 0:
            return
        step = self._manager.current_step
        if step is None or step.id not in _IMPORT_STEPS:
            return
        hv = getattr(self._host, "history_view", None)
        self._pending_history_open = True
        if hv is not None:
            if hasattr(hv, "close_import_workspace"):
                hv.close_import_workspace()
            if hasattr(hv, "load_history"):
                hv.load_history()
        if not getattr(hv, "is_loading", False):
            self._on_history_loaded()

    def _on_history_loaded(self) -> None:
        if not self._pending_history_open or not self.active:
            return
        self._pending_history_open = False
        hv = getattr(self._host, "history_view", None)
        if hv is None or not getattr(hv, "games", []):
            return
        step = self._manager.current_step
        if step is not None and step.id in _IMPORT_STEPS:
            self._manager.jump_to("journey.history_open")

    def _on_game_loaded(self, _game: object) -> None:
        if not self.active:
            return
        step = self._manager.current_step
        if step is not None and step.id in _PRE_ANALYSIS_STEPS:
            self._manager.jump_to("journey.analyze_game")

    def _on_analysis_started(self) -> None:
        if not self.active:
            return
        step = self._manager.current_step
        if step is None or step.id != "journey.analyze_game":
            return
        self._paused_for_analysis = True
        self._manager.pause(tr("toast.tour.analyzing_pause"))
        ToastManager.info(
            self._host,
            tr("toast.tour.analyzing_resume"),
        )

    def _on_analysis_completed(self, _game: object) -> None:
        if not self.active or not self._paused_for_analysis:
            return
        self._paused_for_analysis = False
        if (
            hasattr(self._host, "stack")
            and self._host.stack.currentIndex() != PAGE_ANALYSIS
            and hasattr(self._host, "_do_switch_page")
        ):
            self._host.sidebar.set_active(PAGE_ANALYSIS)
            self._host._do_switch_page(PAGE_ANALYSIS, user_initiated=False)
        self._manager.jump_to("journey.engine_lines")

    def _on_analysis_stopped(self, *_args) -> None:
        if not self.active or not self._paused_for_analysis:
            return
        self._paused_for_analysis = False
        self._manager.stop_silently()
        ToastManager.info(
            self._host,
            tr("toast.tour.analysis_stopped"),
        )

    def _on_stack_changed(self, page_index: int) -> None:
        if not self.active or page_index != PAGE_EXPLORER:
            return
        step = self._manager.current_step
        if step is not None and step.id == "journey.explore_from_here":
            self._manager.jump_to("journey.handoff_explore")
