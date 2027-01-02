import os
import sys

import chess
from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMenu,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.analyzer import Analyzer
from src.backend.analysis.chess_utils import position_key
from src.backend.analysis.engine import EngineManager, resolve_engine_path
from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.historic_games import get_random_historic_position
from src.constants import (
    APP_VERSION,
    PAGE_ANALYSIS,
    PAGE_HISTORY,
    PAGE_PLAY,
    PAGE_SETTINGS,
)
from src.gui.analysis import CapturedPiecesWidget, MoveControls
from src.gui.analysis.variation import VariationGraph, VariationMode
from src.gui.app.analysis_controller import AnalysisController
from src.gui.app.batch_controller import BatchController
from src.gui.app.game_loading_controller import GameLoadingController
from src.gui.board import Board, BoardConfig, BoardGameHeader, BoardPanel
from src.gui.components import (
    BadgeVariant,
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    FadedStackedWidget,
    FlowLayout,
    Label,
    LoadingOverlay,
    RichTextLabel,
    Sidebar,
    StatusBadge,
    TextRole,
    TextTone,
    ToastManager,
    TooltipManager,
    WelcomePanel,
    confirm_dialog,
)
from src.gui.main_window.navigation_mixin import NavigationMixin
from src.gui.main_window.status_bar_mixin import StatusBarMixin
from src.gui.main_window.theme_mixin import ThemeMixin
from src.gui.main_window.tour_mixin import TourMixin
from src.gui.main_window.update_mixin import UpdateMixin
from src.gui.main_window.variation_mixin import VariationMixin
from src.gui.resources import ResourceManager
from src.gui.styles import Styles
from src.gui.theme import Motion, ThemeManager
from src.gui.tour.definitions import build_registry
from src.gui.tour.manager import TourManager
from src.gui.tour.overlay import TourOverlay
from src.gui.utils.assets import app_logo_path
from src.gui.views.analysis_view import AnalysisPanel, MoveListPanel
from src.gui.views.explorer import ExplorerView
from src.gui.views.history_view import HistoryView
from src.i18n import tr
from src.utils.config import ConfigManager
from src.utils.logger import logger


def _stop_thread(thread, timeout: int | None = None, signals: tuple = ()):
    """Safely disconnect signals, quit, and wait for a QThread to terminate."""
    if thread is not None and thread.isRunning():
        for sig in signals:
            try:
                sig.disconnect()
            except (TypeError, RuntimeError):
                pass
        thread.quit()
        if timeout is not None:
            thread.wait(timeout)
        else:
            thread.wait()


class MainWindow(
    NavigationMixin,
    VariationMixin,
    StatusBarMixin,
    ThemeMixin,
    TourMixin,
    UpdateMixin,
    QMainWindow,
):
    """Main application window: layout host and controller signal bus."""

    # Emitted with the new ply index (-1 = start position) whenever the
    # analysis board moves, whether from a click, a button or a shortcut.
    move_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self.analysis_controller = AnalysisController()
        self.analysis_controller.attach(self)
        self.batch_controller = BatchController()
        self.batch_controller.attach(self)
        self.game_loading_controller = GameLoadingController()
        self.game_loading_controller.attach(self)
        self.setWindowTitle(tr("window.title"))
        self._apply_default_window_size()

        # State
        self.games = []
        self.current_game = None
        self._settings_view = None
        self._drop_highlight_active = False
        self._sidebar_animating = False
        self._replay_advancing = False
        self.config_manager = ConfigManager()
        Motion.set_mode(self.config_manager.motion_mode)
        ToastManager.configure(position=self.config_manager.toast_position)
        TooltipManager.set_enabled(self.config_manager.tooltips_enabled)
        resolved = resolve_engine_path(self.config_manager)
        self.engine_path = resolved or self.config_manager.engine_path
        self.analyzer = Analyzer(
            EngineManager(self.engine_path, config_manager=self.config_manager)
        )
        self.history_manager = GameHistoryManager()
        self.resource_manager = ResourceManager()
        self.tour_registry = build_registry(strict=False)
        self.tour_manager = TourManager(
            self.tour_registry,
            parent=self,
            state_reader=lambda: self.config_manager.tours,
            state_writer=self.config_manager.set_tours,
            app_version=APP_VERSION,
        )

        # Restore the last known window geometry, if any.
        self._restore_window_state()

        # Set Window Icon
        icon_path = app_logo_path()
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))

        # Initialize ThemeManager and opt into shell + active-page scoped
        # stylesheets before restoring saved theme/building views so startup
        # never stamps and tears down a global QApplication stylesheet.
        self._theme_manager = ThemeManager(parent=self)
        ThemeManager.register_scoped_host(self)

        # Applies the saved theme + accent; signature bundles (Dracula) keep
        # their own accent instead of the stored one.
        self.restore_saved_theme()

        self._theme_manager.theme_changed.connect(self._on_theme_changed)
        self._theme_manager.accent_changed.connect(self._on_accent_changed)

        # UI Setup
        self.setup_ui()
        self.setAcceptDrops(True)

        # Apply Theme
        self.refresh_theme()

        # Tour overlay — bound to TourManager and OverlayManager stack
        self.tour_overlay = TourOverlay(self, self.tour_manager)
        self.tour_overlay.hide()
        self.tour_manager.set_overlay(self.tour_overlay)
        self._init_tour_hooks()

        # Style the status bar itself
        # (chrome owned by the global QSS template via QStatusBar)

        self._engine_pill = Label("", role=TextRole.CAPTION, weight=600)
        self._engine_pill.setContentsMargins(6, 0, 6, 0)
        self.statusBar().addWidget(self._engine_pill)

        # Thin separator — only shown when there is a real status message.
        self._status_sep = Label("│", role=TextRole.CAPTION, tone=TextTone.MUTED)
        self._status_sep.setContentsMargins(4, 0, 4, 0)
        self._status_sep.hide()
        self.statusBar().addWidget(self._status_sep)

        self._status_lbl = Label(
            tr("status.ready"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        self._status_lbl.hide()
        self.statusBar().addWidget(self._status_lbl)

        # Spinner timer for Calculating animation
        self._spinner_frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
        self._spinner_idx = 0
        self._spinner_timer = QTimer(self)
        self._spinner_timer.timeout.connect(self._tick_spinner)

        self._refresh_engine_status()
        self.batch_controller.init()
        self._wire_controllers()

        # Overlay
        self.loading_overlay = LoadingOverlay(self)
        self.loading_overlay.resize(self.size())
        self._sync_boot_stylesheets()

        # Check for updates (in background)
        self.check_for_updates()

    # ------------------------------------------------------------------
    # Window geometry persistence
    # ------------------------------------------------------------------

    def _wire_controllers(self) -> None:
        """Connect controller events instead of calling across window mixins."""
        analysis = self.analysis_controller
        analysis.analysis_completed.connect(self._sync_batch_after_analysis)
        analysis.analysis_cancelled.connect(self._sync_batch_after_analysis)
        analysis.analysis_failed.connect(
            lambda _error: self._sync_batch_after_analysis(self.current_game)
        )

    def _sync_batch_after_analysis(self, game) -> None:
        game_id = getattr(game, "game_id", None) if game else None
        self.batch_controller._sync_paused_batch(game_id)

    def dragEnterEvent(self, event):
        self.game_loading_controller.handle_drag_enter(event)

    def dragLeaveEvent(self, event):
        self.game_loading_controller.handle_drag_leave(event)

    def dropEvent(self, event):
        self.game_loading_controller.handle_drop(event)

    def _apply_default_window_size(self):
        """Pick a first-launch size from the user's actual screen."""
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(1600, 900)
            return
        available = screen.availableGeometry()
        self.resize(
            max(1280, min(1920, int(available.width() * 0.85))),
            max(720, min(1080, int(available.height() * 0.85))),
        )

    def _restore_window_state(self):
        """Restore the main window's last-known position, size, and window mode."""
        if not self.config_manager.remember_window_geometry:
            return
        state = self.config_manager.window_state
        try:
            x = state.get("x")
            y = state.get("y")
            w = state.get("width")
            h = state.get("height")
            maximized = bool(state.get("maximized", False))
            fullscreen = bool(state.get("fullscreen", False))
        except AttributeError:
            return

        def _coerce(value):
            if isinstance(value, bool):
                return None
            if isinstance(value, (int, float)):
                return int(value)
            return None

        width = _coerce(w) or None
        height = _coerce(h) or None
        pos_x = _coerce(x)
        pos_y = _coerce(y)

        screens = QGuiApplication.screens()
        target_screen = QGuiApplication.primaryScreen()
        if pos_x is not None and pos_y is not None and screens:
            probe = self.frameGeometry()
            probe.moveTopLeft(QPoint(pos_x, pos_y))
            for screen in screens:
                if screen.availableGeometry().intersects(probe):
                    target_screen = screen
                    break

        avail = target_screen.availableGeometry() if target_screen is not None else None
        if width and height:
            # Qt's offscreen plugin reports a synthetic 800x800 screen; only
            # clamp saved dimensions on real displays so normal sizes aren't shrunk.
            if avail is not None and QGuiApplication.platformName() != "offscreen":
                width = min(width, avail.width())
                height = min(height, avail.height())
            self.resize(width, height)
        if pos_x is not None and pos_y is not None and avail is not None:
            if QGuiApplication.platformName() == "offscreen":
                probe = self.frameGeometry()
                probe.moveTopLeft(QPoint(pos_x, pos_y))
                if any(
                    screen.availableGeometry().intersects(probe)
                    for screen in screens
                ):
                    self.move(pos_x, pos_y)
            else:
                clamped_x = max(
                    avail.left(), min(pos_x, avail.right() - self.width() + 1)
                )
                clamped_y = max(
                    avail.top(), min(pos_y, avail.bottom() - self.height() + 1)
                )
                self.move(clamped_x, clamped_y)
        if fullscreen:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowFullScreen)
        elif maximized:
            self.setWindowState(self.windowState() | Qt.WindowState.WindowMaximized)

    def _save_window_state(self):
        """Persist the current window geometry and mode to the user config."""
        if not self.config_manager.remember_window_geometry:
            return
        maximized = self.isMaximized()
        fullscreen = self.isFullScreen()
        geom = self.normalGeometry() if (maximized or fullscreen) else self.frameGeometry()
        self.config_manager.set(
            "window_state",
            {
                "x": geom.x(),
                "y": geom.y(),
                "width": geom.width() if (maximized or fullscreen) else self.width(),
                "height": geom.height() if (maximized or fullscreen) else self.height(),
                "maximized": maximized,
                "fullscreen": fullscreen,
            },
        )

    def closeEvent(self, event):
        """Save window geometry and cleanly shut down background workers on close."""
        try:
            self._save_window_state()
        except Exception as e:  # pragma: no cover - defensive
            logger.error(f"Failed to save window state: {e}")

        # Check if we are already shutting down to make repeated closes harmless.
        if getattr(self, "_closing", False):
            event.accept()
            return

        # Apply any queued analysis payload before widgets go away.
        try:
            self.analysis_controller._flush_analysis_updates()
        except Exception as e:  # pragma: no cover - defensive
            logger.debug(f"Failed to flush analysis UI on close: {e}")

        batch_worker = self.batch_controller._batch_worker
        coordinator = getattr(self, "analysis_coordinator", None)
        batch_running = bool(
            batch_worker is not None
            or (coordinator is not None and coordinator.batch_running)
        )
        single_running = self.analysis_controller.is_running
        if batch_running or single_running:
            message = (
                tr("dialog.exit.batch_running_message")
                if batch_running
                else tr("dialog.exit.analysis_running_message")
            )
            if not confirm_dialog(
                self,
                tr("dialog.exit.analysis_running_title"),
                message,
                confirm_label=tr("dialog.exit.stop_and_exit"),
                cancel_label=tr("dialog.exit.keep_analyzing"),
            ):
                event.ignore()
                return
            if batch_running:
                self.batch_controller._stop_batch_for_exit()

        self._closing = True

        # Stop any open tours (persisting active dismissals) and in-window overlays
        try:
            self._shutdown_tour()
        except Exception as e:
            logger.error(f"Failed to stop tour manager: {e}")

        overlay_manager = getattr(self, "_overlay_manager", None)
        if overlay_manager is not None:
            try:
                overlay_manager.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop overlay manager: {e}")

        # Stop the shared live-engine sessions cleanly
        if hasattr(self, "move_list_panel") and hasattr(self.move_list_panel, "session"):
            try:
                self.move_list_panel.session.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop analysis live session: {e}")

        # Stop explorer's live engine session and classifier worker
        if hasattr(self, "explorer_view"):
            try:
                if hasattr(self.explorer_view, "session"):
                    self.explorer_view.session.shutdown()
                classifier = getattr(self.explorer_view, "classifier", None)
                if classifier is not None:
                    classifier.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop explorer engine workers: {e}")

        # Stop Play & Learn engine worker and save any ongoing match
        play_view = getattr(self, "_play_view", None)
        if play_view is not None:
            try:
                play_view.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop play view workers: {e}")

        # Stop the full-analysis controller (timer + worker)
        if hasattr(self, "analysis_controller"):
            try:
                self.analysis_controller.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop full analysis worker: {e}")

        # Stop a dropped-PGN indexing worker
        if hasattr(self, "game_loading_controller"):
            try:
                self.game_loading_controller.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop PGN index worker: {e}")

        # Stop batch timing/worker state that did not go through the exit prompt
        if hasattr(self, "batch_controller"):
            try:
                self.batch_controller.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop batch controller: {e}")

        # Stop the AI summary/coach workers owned by the analysis tabs
        if hasattr(self, "analysis_panel") and self.analysis_panel:
            try:
                self.analysis_panel.shutdown()
            except Exception as e:
                logger.error(f"Failed to stop analysis panel workers: {e}")

        # Stop metrics workers if running
        if hasattr(self, "metrics_view") and self.metrics_view:
            sw = getattr(self.metrics_view, "stats_worker", None)
            if sw is not None:
                _stop_thread(sw, signals=(getattr(sw, "finished", None),))
            mw = getattr(self.metrics_view, "worker", None)
            if mw is not None:
                _stop_thread(
                    mw, signals=(getattr(mw, "finished", None), getattr(mw, "error", None))
                )

        # Stop SettingsView test worker if running
        settings_view = self._settings_view
        if settings_view is not None:
            prev = getattr(settings_view, "_test_worker", None)
            if prev is not None:
                _stop_thread(prev, timeout=1000, signals=(getattr(prev, "done", None),))

        # Stop update worker and timer if running
        if hasattr(self, "_update_timer") and self._update_timer.isActive():
            self._update_timer.stop()

        if hasattr(self, "update_worker") and self.update_worker:
            if hasattr(self.update_worker, "cancel"):
                self.update_worker.cancel()
            _stop_thread(
                self.update_worker,
                timeout=1000,
                signals=(getattr(self.update_worker, "update_checked", None),),
            )

        # Stop all remaining registered workers (History, import workspace,
        # settings tasks, dialogs, Coach/Metrics) before releasing DB resources.
        from src.gui.utils.worker_registry import shutdown_all

        try:
            shutdown_all()
        except Exception as e:
            logger.error(f"Failed to stop registered background workers: {e}")

        # Clean up analyzer and database resources
        if hasattr(self, "analyzer") and self.analyzer:
            try:
                self.analyzer.close()
            except Exception as e:
                logger.error(f"Failed to close analyzer: {e}")

        # Clean up explorer view databases
        if hasattr(self, "explorer_view") and self.explorer_view:
            try:
                if hasattr(self.explorer_view, "opening_db") and self.explorer_view.opening_db:
                    self.explorer_view.opening_db.close()
                if (
                    hasattr(self.explorer_view, "polyglot_service")
                    and self.explorer_view.polyglot_service
                ):
                    self.explorer_view.polyglot_service.close()
            except Exception as e:
                logger.error(f"Failed to close explorer view resources: {e}")

        # Checkpoint SQLite database WAL sidecar files on exit. Use the live
        # manager: constructing a new one reruns migrations and backfills.
        try:
            self.history_manager.checkpoint()
        except Exception as e:
            logger.debug(f"Failed to checkpoint game history on exit: {e}")

        ThemeManager.unregister_scoped_host(self)
        super().closeEvent(event)

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Sidebar
        self.sidebar = Sidebar(self.config_manager)
        self.sidebar.page_changed.connect(
            lambda index: self.switch_page(index, user_initiated=True)
        )
        self.sidebar.animation_changed.connect(
            self.analysis_controller._on_sidebar_animation_changed
        )
        main_layout.addWidget(self.sidebar)

        # Stacked Widget for Pages
        self.stack = FadedStackedWidget()
        main_layout.addWidget(self.stack)

        # --- Page 0: Analysis View ---
        self.analysis_page = QWidget()
        self.setup_analysis_page(self.analysis_page)
        self.stack.addWidget(self.analysis_page)

        # --- Page 1: Explorer View ---
        self.explorer_view = ExplorerView(self.config_manager)
        self.explorer_view.play_position_requested.connect(
            self.play_position_from_explorer
        )
        self.stack.addWidget(self.explorer_view)

        # --- Page 2: History View ---
        self.history_view = HistoryView(self.config_manager)
        self.history_view.game_selected.connect(
            self.game_loading_controller.load_game_from_history
        )
        self.history_view.game_action_requested.connect(
            self.game_loading_controller.on_game_action_requested
        )
        self.history_view.game_deleted.connect(self.on_history_changed)
        self.history_view.games_imported.connect(self.on_history_changed)
        self.history_view.history_cleared.connect(self.on_history_changed)
        self.history_view.open_imported_game.connect(
            self.game_loading_controller._on_imported_game_requested
        )
        self.history_view.history_loaded.connect(self._on_history_loaded_for_tour)
        self.stack.addWidget(self.history_view)

        # --- Page 3: Metrics View (created on first visit; keeps Matplotlib
        # and the dashboard build off the first-launch path) ---
        self.metrics_view = None
        self.metrics_placeholder = QWidget()
        self.stack.addWidget(self.metrics_placeholder)

        # --- Page 4: Settings View (created on first visit; keeps 21 settings
        # cards, galleries, and sound/board previews off the first-launch path) ---
        self.settings_placeholder = QWidget()
        self.stack.addWidget(self.settings_placeholder)

        # --- Page 5: Play & Learn View (created lazily on first visit) ---
        self._play_view = None
        self.play_placeholder = QWidget()
        self.stack.addWidget(self.play_placeholder)

        self.sidebar.set_active(0)
        self.stack.setCurrentIndex(0)

        self._setup_shortcuts()

    @property
    def settings_view(self):
        """Return the settings page, constructing it on first access."""
        return self._ensure_settings_view()

    def _ensure_settings_view(self):
        """Create and wire the settings page on first visit/access."""
        if self._settings_view is not None:
            return self._settings_view
        from src.gui.views.settings_view import SettingsView

        # Parent at construction so macOS full-screen never sees a stray
        # top-level window while the page is being built and reparented.
        view = SettingsView(self.stack)
        view.engine_path_changed.connect(self.update_engine_path)
        view.engine_settings_changed.connect(self.apply_engine_settings)
        view.llm_config_changed.connect(self.update_llm_config)
        view.usernames_changed.connect(self.on_usernames_changed)
        view.sidebar_prefs_changed.connect(self.sidebar.apply_preferences)
        view.appearance_prefs_changed.connect(
            self.history_view.apply_default_view_mode
        )
        view.analysis_prefs_changed.connect(
            self.analysis_controller.sync_analysis_prefs
        )
        view.tour_settings.replay_requested.connect(self.replay_tour)
        if self.metrics_view is not None:
            view.appearance_prefs_changed.connect(
                self.metrics_view.reload_dashboard
            )

        def _on_play_stats_pref_changed() -> None:
            if self.metrics_view is not None:
                self.metrics_view.mark_dirty()
            play_view = getattr(self, "_play_view", None)
            if play_view is not None:
                play_view.invalidate_puzzle_cache()
            else:
                from src.backend.play.progress_store import PlayProgressStore

                PlayProgressStore().invalidate_puzzle_index()

        view.play_prefs_changed.connect(_on_play_stats_pref_changed)
        self._settings_view = view
        if hasattr(self, "shortcut_manager"):
            self._wire_shortcut_card(view)

        placeholder = getattr(self, "settings_placeholder", None)
        if placeholder is not None:
            self.stack.removeWidget(placeholder)
            placeholder.deleteLater()
            self.settings_placeholder = None
        self.stack.insertWidget(PAGE_SETTINGS, view)
        if ThemeManager.has_scoped_hosts():
            ThemeManager.sync_widget_stylesheet(view)
        return view

    @property
    def play_view(self):
        """Return the Play & Learn page, constructing it on first access."""
        return self._ensure_play_view()

    def _sync_actions_menu(self) -> None:
        from src.backend.play import game_has_user_mistakes

        game = getattr(self, "current_game", None)
        has_game = bool(game is not None and getattr(game, "game_id", None))
        usernames = []
        if self.config_manager is not None:
            for key in ("chesscom_username", "lichess_username"):
                val = str(self.config_manager.get(key) or "").strip()
                if val:
                    usernames.append(val)
        show_retry = has_game and game_has_user_mistakes(game, usernames)
        self._action_explore.setVisible(has_game)
        self._action_play_here.setVisible(has_game)
        self._action_retry_mistakes.setVisible(show_retry)
        self._actions_sep.setVisible(has_game)

    def _ensure_play_view(self):
        """Create and wire the Play & Learn page lazily on first visit."""
        if self._play_view is not None:
            return self._play_view
        from src.gui.views.play import PlayView

        view = PlayView(
            engine_path=self.engine_path,
            config_manager=self.config_manager,
            history_manager=self.history_manager,
            parent=self.stack,
        )
        view.history_changed.connect(self.on_history_changed)
        def _analyze_play_pgn(pgn: str) -> None:
            if self.game_loading_controller._parse_and_load_game(pgn):
                self.sidebar.set_active(PAGE_ANALYSIS)
                self.switch_page(PAGE_ANALYSIS)

        view.analyze_pgn_requested.connect(_analyze_play_pgn)
        view.open_history_requested.connect(
            lambda: (self.sidebar.set_active(PAGE_HISTORY), self.switch_page(PAGE_HISTORY))
        )
        def _open_engine_history() -> None:
            self.sidebar.set_active(PAGE_HISTORY)
            self.switch_page(PAGE_HISTORY)
            hv = getattr(self, "history_view", None)
            sf = getattr(hv, "source_filter", None) if hv is not None else None
            if sf is not None and hasattr(sf, "set_current_value"):
                sf.set_current_value("chessAnalyzer")

        view.open_engine_history_requested.connect(_open_engine_history)
        def _open_retry_in_analysis(
            game_id: str, ply: int, fen_before: str, uci: str
        ) -> None:
            target_idx = max(0, ply - 1) if (fen_before and uci) else ply
            self.game_loading_controller.load_game_from_metrics(
                game_id, move_index=target_idx
            )
            if fen_before and uci:
                self._on_variation_requested(fen_before, uci)

        view.open_analysis_move_requested.connect(_open_retry_in_analysis)
        self._play_view = view

        placeholder = getattr(self, "play_placeholder", None)
        if placeholder is not None:
            self.stack.removeWidget(placeholder)
            placeholder.deleteLater()
            self.play_placeholder = None
        self.stack.insertWidget(PAGE_PLAY, view)
        if ThemeManager.has_scoped_hosts():
            ThemeManager.sync_widget_stylesheet(view)
        return view

    def reload_settings_from_config(self) -> None:
        """Reload the settings page from config only if it has been built."""
        if self._settings_view is not None:
            self._settings_view.reload_from_config()

    def _ensure_metrics_view(self) -> bool:
        """Create the dashboard (and import Matplotlib) on first use."""
        if self.metrics_view is not None:
            return False
        from src.gui.views.metrics_view import MetricsWidget

        view = MetricsWidget(self.config_manager, self.history_manager, self.stack)
        view.request_settings.connect(
            lambda: (self.sidebar.set_active(4), self.switch_page(4))
        )
        view.game_selected.connect(
            self.game_loading_controller.load_game_from_metrics
        )
        view.drill_down_opened.connect(self._on_drill_down_opened)
        view.drill_down_closed.connect(self._on_drill_down_closed)
        view.dashboard_ready.connect(self._on_metrics_dashboard_ready)
        if self._settings_view is not None:
            self._settings_view.appearance_prefs_changed.connect(
                view.reload_dashboard
            )

        self.stack.removeWidget(self.metrics_placeholder)
        self.metrics_placeholder.deleteLater()
        self.metrics_placeholder = None
        self.stack.insertWidget(3, view)
        self.metrics_view = view
        if ThemeManager.has_scoped_hosts():
            ThemeManager.sync_widget_stylesheet(view)
        return True

    def setup_analysis_page(self, parent_widget):
        main_layout = QVBoxLayout(parent_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header Bar Container for Chess Analysis
        # (chrome owned by the global QSS template via #AnalysisHeaderBar)
        self.analysis_header_bar = QFrame()
        self.analysis_header_bar.setObjectName("AnalysisHeaderBar")
        header_layout = QHBoxLayout(self.analysis_header_bar)
        header_layout.setContentsMargins(40, 12, 40, 12)

        # Workspace-only title. The landing hides the whole header bar, so this
        # never appears above the empty-state hero.
        self.title_lbl = Label(tr("analysis.header.title"), role=TextRole.PAGE_TITLE)
        header_layout.addWidget(self.title_lbl)

        header_layout.addSpacing(12)
        self.game_info_label = Label(
            tr("analysis.header.no_game"),
            role=TextRole.BODY,
            weight=600,
            tone=TextTone.SECONDARY,
        )
        self.game_info_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.game_info_label.setMaximumWidth(520)
        header_layout.addWidget(self.game_info_label)

        header_layout.addStretch()

        # Grouped Actions menu (keeps header bar to 2 controls: Actions + Analyze)
        self.btn_actions = Button(
            tr("analysis.header.actions_btn"),
            ButtonVariant.FILLED,
            icon="sliders-h",
        )
        self.btn_actions.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.actions_menu = QMenu(self)
        self._action_explore = self.actions_menu.addAction(
            tr("analysis.header.explore_btn")
        )
        self._action_explore.setToolTip(tr("analysis.header.explore_tooltip"))
        self._action_explore.triggered.connect(self.explore_current_position)

        self._action_play_here = self.actions_menu.addAction(
            tr("play.handoff.play_from_here")
        )
        self._action_play_here.setToolTip(tr("play.handoff.play_from_here_tooltip"))
        self._action_play_here.triggered.connect(self.play_current_position)

        self._action_retry_mistakes = self.actions_menu.addAction(
            tr("play.retry.action.practice_game")
        )
        self._action_retry_mistakes.setToolTip(
            tr("play.retry.action.practice_game_tooltip")
        )
        self._action_retry_mistakes.triggered.connect(self.retry_current_game_mistakes)

        self._actions_sep = self.actions_menu.addSeparator()
        self._action_load_game = self.actions_menu.addAction(
            tr("empty.workspace.load_game")
        )
        self._action_load_game.setToolTip(tr("empty.workspace.load_game_tooltip"))
        self._action_load_game.triggered.connect(
            lambda: self.game_loading_controller.open_load_dialog()
        )

        self.actions_menu.aboutToShow.connect(self._sync_actions_menu)
        self.btn_actions.setMenu(self.actions_menu)
        header_layout.addWidget(self.btn_actions)

        # Analyze Game Button
        self.btn_analyze = Button(
            tr("analysis.header.analyze_btn"),
            ButtonVariant.PRIMARY,
            icon="play",
            on_click=lambda: self.analysis_controller.start_analysis(),
        )
        header_layout.addWidget(self.btn_analyze)

        main_layout.addWidget(self.analysis_header_bar)

        # Splitter
        # (chrome owned by the global QSS template via QSplitter)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter = splitter
        splitter.setHandleWidth(2)
        main_layout.addWidget(splitter, 1)

        # Left: Move List
        self.left_widget = QWidget()
        self.left_widget.setMinimumWidth(240)
        # Cap the pane so a wide drag does not leave the move columns mostly empty.
        self.left_widget.setMaximumWidth(420)
        Styles.apply_background(self.left_widget)
        left_layout = QVBoxLayout(self.left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)

        self.move_list_panel = MoveListPanel(self.engine_path, config_manager=self.config_manager)
        self.move_list_panel.move_selected.connect(self.on_move_selected)
        # Wire live-engine lifecycle to the status bar indicator
        self.move_list_panel.session.state_changed.connect(self._on_live_engine_state)
        left_layout.addWidget(self.move_list_panel)

        splitter.addWidget(self.left_widget)

        # Center: Board
        self.center_widget = QWidget()
        self.center_widget.setMinimumWidth(420)
        Styles.apply_background(self.center_widget)
        center_layout = QVBoxLayout(self.center_widget)
        self.center_layout = center_layout
        center_layout.setContentsMargins(6, 6, 6, 6)
        center_layout.setSpacing(6)

        self.captured_white = CapturedPiecesWidget(side="white")
        self.captured_black = CapturedPiecesWidget(side="black")
        self.captured_widget = self.captured_white

        self.board_widget = Board(BoardConfig(wheel_navigation=True))
        self.board_widget.wheel_navigate.connect(self._on_board_wheel)
        self.board_panel = BoardPanel(
            self.board_widget, self.captured_white, self.captured_black
        )

        # Hero empty-state CTA card placed prominently above the board
        # (chrome owned by Card, with active dropHighlight accent on drag).
        self.empty_state_cta = Card(
            variant=CardVariant.GHOST,
            size=CardSize.COMPACT,
            padding=(14, 6),
            spacing=8,
            radius=8,
            object_name="EmptyStateCTA",
        )
        cta_layout = self.empty_state_cta.body_layout
        cta_layout.setSpacing(8)

        hero_actions_host = QWidget()
        Styles.apply_transparent(hero_actions_host)
        hero_policy = QSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        hero_policy.setHeightForWidth(True)
        hero_actions_host.setSizePolicy(hero_policy)
        hero_actions = FlowLayout(
            hero_actions_host,
            horizontal_spacing=10,
            vertical_spacing=8,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )

        self.btn_hero_load = Button(
            tr("empty.workspace.load_game"),
            ButtonVariant.PRIMARY,
            icon="folder-open",
            on_click=lambda: self.game_loading_controller.open_load_dialog(),
        )
        self.btn_hero_load.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_hero_load.setToolTip(tr("empty.workspace.load_game_tooltip"))
        hero_actions.addWidget(self.btn_hero_load)

        self.btn_hero_paste = Button(
            tr("empty.workspace.paste_pgn"),
            ButtonVariant.FILLED,
            icon="paste",
            on_click=self.game_loading_controller.paste_pgn_from_clipboard,
        )
        self.btn_hero_paste.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_hero_paste.setToolTip(tr("empty.workspace.paste_pgn_tooltip"))
        hero_actions.addWidget(self.btn_hero_paste)

        cta_layout.addWidget(hero_actions_host)

        hint_host = QWidget()
        Styles.apply_transparent(hint_host)
        hint_policy = QSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        hint_policy.setHeightForWidth(True)
        hint_host.setSizePolicy(hint_policy)
        hint_row = FlowLayout(
            hint_host,
            horizontal_spacing=8,
            vertical_spacing=6,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )

        self._hero_hint_default = tr("empty.workspace.drop_hint")
        self.lbl_hero_hint = Label(
            self._hero_hint_default,
            role=TextRole.CAPTION,
            weight=500,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        self.lbl_hero_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint_row.addWidget(self.lbl_hero_hint)

        open_key = "⌘O" if sys.platform == "darwin" else "Ctrl+O"
        paste_key = "⌘V" if sys.platform == "darwin" else "Ctrl+V"
        self.lbl_hero_keys = StatusBadge(
            tr("empty.workspace.keys_hint", open_key=open_key, paste_key=paste_key),
            TextTone.MUTED,
            variant=BadgeVariant.QUIET,
            font_size=11,
            weight=600,
            padding="2px 8px",
            radius=9,
        )
        hint_row.addWidget(self.lbl_hero_keys)

        cta_layout.addWidget(hint_host)

        self.board_game_header = BoardGameHeader()
        self.board_game_header.setVisible(False)
        center_layout.addWidget(
            self.board_game_header, 0, Qt.AlignmentFlag.AlignHCenter
        )

        center_layout.addWidget(self.empty_state_cta, 0, Qt.AlignmentFlag.AlignHCenter)
        center_layout.addWidget(self.board_panel, 1)

        self.variation_graph = VariationGraph()
        center_layout.addWidget(self.variation_graph)

        self.controls = MoveControls()
        self.controls.first_clicked.connect(self.go_first)
        self.controls.prev_clicked.connect(self.go_prev)
        self.controls.next_clicked.connect(self.go_next)
        self.controls.last_clicked.connect(self.go_last)
        self.controls.flip_clicked.connect(self.flip_board)
        self.controls.replay_toggled.connect(self._toggle_replay)
        # The follow control lives with the playback chrome; keep the historical
        # `btn_follow` alias so analysis mixin state helpers stay page-agnostic.
        self.btn_follow = self.controls.btn_follow
        self.controls.follow_toggled.connect(
            self.analysis_controller._on_follow_toggled
        )
        self.move_list_panel.move_list.state_changed.connect(
            self.controls.set_navigation_state
        )
        self.controls.set_navigation_state(-1, 0)
        center_layout.addWidget(self.controls, 0, Qt.AlignmentFlag.AlignHCenter)
        self.board_widget.board_side_changed.connect(self._sync_board_chrome_widths)

        # ── Historic Game Info Bar (empty-state only, shown below board) ──────
        self.historic_info_bar = QFrame()
        self.historic_info_bar.setObjectName("HistoricInfoBar")
        self.historic_info_bar.setVisible(False)
        hib_outer = QVBoxLayout(self.historic_info_bar)
        hib_outer.setContentsMargins(16, 12, 16, 12)
        hib_outer.setSpacing(6)

        # Row 1: title + shuffle button
        hib_top = QHBoxLayout()
        hib_top.setSpacing(8)
        self._hib_title = Label(
            "",
            role=TextRole.SUBHEADING,
            size=15,
            weight=600,
        )
        self._hib_title.setWordWrap(False)
        hib_top.addWidget(self._hib_title)

        self._hib_turn = StatusBadge("", "neutral")
        hib_top.insertWidget(1, self._hib_turn)

        hib_top.addStretch()
        self.btn_hib_reveal = Button(
            tr("landing.historic.reveal_btn"),
            ButtonVariant.TONAL,
            ButtonSize.SM,
            icon="eye",
            on_click=self._reveal_historic_move,
        )
        self.btn_hib_reveal.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_hib_reveal.setToolTip(tr("landing.historic.reveal_tooltip"))
        hib_top.addWidget(self.btn_hib_reveal)
        self.btn_hib_explore = Button(
            tr("landing.historic.explore_btn"),
            ButtonVariant.FILLED,
            ButtonSize.SM,
            icon="compass",
            on_click=self._explore_historic_position,
        )
        self.btn_hib_explore.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_hib_explore.setToolTip(tr("analysis.header.explore_tooltip"))
        self.btn_hib_explore.hide()
        hib_top.addWidget(self.btn_hib_explore)
        self._btn_shuffle = Button(
            tr("landing.historic.next_btn"),
            ButtonVariant.FILLED,
            ButtonSize.SM,
            icon="random",
            on_click=self._load_random_historic_position,
        )
        self._btn_shuffle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_shuffle.setToolTip(tr("landing.historic.next_tooltip"))
        hib_top.addWidget(self._btn_shuffle)
        hib_outer.addLayout(hib_top)

        # Row 2: players / year / event
        self._hib_meta = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY
        )
        hib_outer.addWidget(self._hib_meta)

        # Row 3: puzzle prompt (turn_desc)
        self._hib_hint = Label(
            "",
            role=TextRole.BODY,
            weight=500,
            wrap=True,
        )
        hib_outer.addWidget(self._hib_hint)

        # Row 4: celebration / blurb row (hidden until famous move is found)
        self._hib_celebration = QFrame()
        self._hib_celebration.setObjectName("HistoricCelebration")
        self._hib_celebration.setVisible(False)
        cel_layout = QHBoxLayout(self._hib_celebration)
        cel_layout.setContentsMargins(10, 8, 10, 8)
        cel_layout.setSpacing(8)
        self._hib_cel_icon = Label("✨", role=TextRole.STAT, size=20)
        cel_layout.addWidget(self._hib_cel_icon)
        self._hib_cel_text = RichTextLabel("", role=TextRole.BODY, wrap=True)
        cel_layout.addWidget(self._hib_cel_text, 1)
        hib_outer.addWidget(self._hib_celebration)

        # (both frames are owned by the global QSS template; the solved
        # property starts false and flips when the famous move is found)
        self._set_celebration_solved(False)

        center_layout.addWidget(self.historic_info_bar)

        # Wire board move_made to historic move detector & analysis variation entry
        self.board_widget.move_made.connect(self._on_board_move_made)
        # Free-board audio: the board resolves each user-driven move (and
        # rejected attempts) to a sound event name.
        self.board_widget.sound_event.connect(self._on_board_sound_event)
        self.analysis_controller.running_changed.connect(
            lambda _running: self._sync_board_interactivity()
        )

        splitter.addWidget(self.center_widget)

        # Right: Analysis
        self.analysis_panel = AnalysisPanel()
        self.analysis_panel.setMinimumWidth(300)
        if self.analysis_panel.layout:
            self.analysis_panel.layout.setContentsMargins(5, 5, 5, 5)
        self.analysis_panel.cache_toggled.connect(
            self.analysis_controller.on_cache_toggled
        )
        self.move_list_panel.lines_updated.connect(self.analysis_panel.update_lines)
        self.analysis_panel.toggle_checkbox.toggled.connect(
            self.move_list_panel.set_engine_lines_enabled
        )
        self.analysis_panel.toggle_checkbox.toggled.connect(
            self.analysis_controller.on_engine_lines_toggled
        )

        # Variation mode: makes the main board playable for "Show best move",
        # "Show refutation" and engine-line clicks without leaving the game.
        self.variation = VariationMode(
            self.board_widget, self.move_list_panel, self.variation_graph
        )
        self.variation.exited.connect(self._on_variation_exited)
        self.variation.position_changed.connect(self._on_variation_position_changed)
        self.variation.tree_changed.connect(self._on_variation_tree_changed)
        self.variation.message.connect(self._on_variation_message)
        self.analysis_panel.variation_requested.connect(self._on_variation_requested)
        self.analysis_panel.line_requested.connect(self._on_coach_line_requested)
        self.analysis_panel.move_requested.connect(self.on_move_selected)
        self.move_list_panel.variation_requested.connect(self._open_variation_tree_for_index)

        splitter.addWidget(self.analysis_panel)

        # Right: Welcome & Project Hub (displayed on empty state when no game is loaded)
        self.welcome_panel = WelcomePanel(parent=self)
        splitter.addWidget(self.welcome_panel)

        splitter.setStretchFactor(0, 25)
        splitter.setStretchFactor(1, 45)
        splitter.setStretchFactor(2, 30)
        splitter.setStretchFactor(3, 0)

        self.game_loading_controller._update_analysis_view_mode(
            has_game=self.current_game is not None
        )

    def showEvent(self, event):
        super().showEvent(event)
        if not self.current_game and hasattr(self, "splitter"):
            total_w = self.splitter.width()
            if total_w > 100:
                left_w = int(total_w * 0.60)
                right_w = total_w - left_w
                self.splitter.setSizes([0, left_w, 0, right_w])
            # Load a random historic position onto the landing board
            QTimer.singleShot(0, self._load_random_historic_position)
        if hasattr(self, "_on_window_shown_for_tour"):
            self._on_window_shown_for_tour()

    # ── Historic landing board helpers ────────────────────────────────────

    def _set_celebration_solved(self, solved: bool) -> None:
        """Flip the celebration frame's accent border via a QSS property.

        The global template owns the actual colours; this only toggles the
        property and forces this one frame to re-evaluate its style.
        """
        if not hasattr(self, "_hib_celebration"):
            return
        self._hib_celebration.setProperty("solved", bool(solved))
        style = self._hib_celebration.style()
        style.unpolish(self._hib_celebration)
        style.polish(self._hib_celebration)
        self._hib_celebration.update()

    def _load_random_historic_position(self):
        """Pick a random position from the curated historic collection and load it onto the board."""
        # Avoid repeating the same game back-to-back
        existing = getattr(self, "_current_historic", None)
        pos = get_random_historic_position()
        if existing and pos.id == existing.id:
            pos = get_random_historic_position()

        self._current_historic = pos
        self._historic_move_found = False
        self._set_celebration_solved(False)

        if hasattr(self, "board_widget"):
            self.board_widget.load_fen(pos.fen, pos.flipped)

        if hasattr(self, "_hib_title"):
            self._hib_title.setText(f"{pos.title}  ·  {pos.year}")
        if hasattr(self, "_hib_meta"):
            self._hib_meta.setText(
                tr(
                    "landing.historic.matchup_meta",
                    white=pos.white,
                    black=pos.black,
                    event=pos.event,
                )
            )
        if hasattr(self, "_hib_hint"):
            self._hib_hint.setText(pos.turn_desc)
        if hasattr(self, "_hib_turn"):
            turn = (
                tr("dialog.promotion.white")
                if chess.Board(pos.fen).turn
                else tr("dialog.promotion.black")
            )
            self._hib_turn.setText(tr("landing.historic.turn_to_move", side=turn))
        if hasattr(self, "_hib_celebration"):
            self._hib_celebration.setVisible(False)
        if hasattr(self, "btn_hib_reveal"):
            self.btn_hib_reveal.setEnabled(True)
            self.btn_hib_reveal.setText(tr("landing.historic.reveal_btn"))
            self.btn_hib_reveal.show()
        if hasattr(self, "btn_hib_explore"):
            self.btn_hib_explore.hide()
        if hasattr(self, "historic_info_bar") and not self.current_game:
            self.historic_info_bar.setVisible(True)

    def _reveal_historic_move(self):
        """Play the curated historic move so the landing puzzle is discoverable."""
        pos = getattr(self, "_current_historic", None)
        if pos is None or getattr(self, "_historic_move_found", False):
            return

        try:
            move = chess.Board(pos.fen).parse_san(pos.famous_move)
        except (ValueError, AssertionError) as e:
            logger.debug(f"Could not reveal historic move: {e}")
            return

        # Load the pre-move FEN so the board has an empty move stack, then push
        # the move onto the widget's internal board.  This lets update_board()
        # read move_stack[-1] and render the from/to highlight automatically.
        self.board_widget.load_fen(pos.fen, pos.flipped)
        self.board_widget.board.push(move)
        self.board_widget.update_board()
        self._celebrate_historic_move(pos)

    def _explore_historic_position(self):
        """Open the revealed landing position in the Explorer page."""
        self.sidebar.set_active(1)
        self.switch_page(1)
        self.explorer_view.load_fen(self.board_widget.board.fen())

    def _sync_board_interactivity(self) -> None:
        """Keep the board playable in review/variations unless full analysis is active."""
        if not hasattr(self, "board_widget"):
            return
        if self.current_game is None or (
            hasattr(self, "variation") and self.variation.is_active
        ):
            self.board_widget.set_interactive(True)
            return
        self.board_widget.set_interactive(
            not bool(getattr(self.analysis_controller, "_full_analysis_running", False))
        )

    def _on_board_sound_event(self, event: str) -> None:
        """Play the sound event resolved by the board for a user move."""
        self.resource_manager.play_sound(event)

    def _on_board_move_made(self, new_fen: str):
        """Handle moves made directly on the board across all main-window modes."""
        if hasattr(self, "variation") and self.variation.is_active:
            return
        if self.current_game:
            board = self.board_widget.board
            if not board.move_stack:
                return
            played_move = board.peek()
            idx = self.board_widget.current_move_index
            if getattr(self.analysis_controller, "_full_analysis_running", False):
                self._set_status(tr("status.variation.finish_analysis_explore"), "warning")
                self.on_move_selected(idx, silent=True)
                return

            moves = self.current_game.moves
            next_idx = idx + 1
            if 0 <= next_idx < len(moves) and moves[next_idx].uci == played_move.uci():
                self.on_move_selected(next_idx, silent=True)
                return

            pre_board = board.copy()
            pre_board.pop()
            self._on_variation_requested(pre_board.fen(), played_move.uci())
            if not self.variation.is_active:
                self.on_move_selected(idx, silent=True)
            return
        pos = getattr(self, "_current_historic", None)
        if pos is None or getattr(self, "_historic_move_found", False):
            return

        try:
            ref_board = chess.Board(pos.fen)
            ref_move = ref_board.parse_san(pos.famous_move)
            ref_board.push(ref_move)
            # Compare piece placement, active color, castling, en-passant.
            if position_key(new_fen) == position_key(ref_board.fen()):
                self._historic_move_found = True
                self._celebrate_historic_move(pos)
        except Exception as e:
            logger.debug(f"Historic move check error: {e}")

    def _celebrate_historic_move(self, pos):
        """Reveal the historical blurb with an accent highlight when the famous move is found."""
        if not hasattr(self, "_hib_celebration"):
            return
        self._historic_move_found = True
        self._hib_cel_text.setText(f"<b>{pos.famous_move}!</b> — {pos.blurb}")
        if hasattr(self, "btn_hib_reveal"):
            self.btn_hib_reveal.setEnabled(False)
            self.btn_hib_reveal.hide()
        if hasattr(self, "btn_hib_explore"):
            self.btn_hib_explore.show()
        self._set_celebration_solved(True)
        self._hib_celebration.setVisible(True)

    def resizeEvent(self, event):
        if hasattr(self, "loading_overlay"):
            self.loading_overlay.resize(self.size())
        if hasattr(self, "tour_overlay"):
            self.tour_overlay.setGeometry(self.rect())
        super().resizeEvent(event)
