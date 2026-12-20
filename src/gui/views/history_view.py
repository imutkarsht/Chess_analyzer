from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QMenu,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.backend.models.analysis_batch import (
    BATCH_CANCELLED,
    BATCH_COMPLETED,
    BATCH_FAILED,
    BATCH_PAUSED,
    BATCHABLE_GAME_STATUSES,
)
from src.backend.storage.game_history import GAME_CSV_COLUMNS, GameHistoryManager
from src.backend.storage.game_query import FAVORITE_ONLY, TAG_MATCH_ALL, GameQuery
from src.backend.storage.tags_repo import MAX_TAGS_PER_GAME
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    GameListWidget,
    Label,
    OverlayManager,
    TextRole,
    ToastHandle,
    ToastManager,
    confirm_dialog,
)
from src.gui.icons import IconStyleManager, icon_qicon
from src.gui.import_workspace import GameBatch, GameImportView
from src.gui.styles import Styles
from src.gui.utils.debounce import Debouncer
from src.gui.utils.smooth_scroll import SmoothScroll
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.gui.views.history_batch import (
    BatchQueueCard,
    BatchSelectionBar,
    UpNextEntry,
)
from src.gui.views.history_filter_bar import HistoryFilterBar
from src.gui.views.history_tags import TagPickerPanel
from src.i18n import tr, trn
from src.utils.format_utils import format_clock
from src.utils.logger import logger
from src.workers.history import (
    AnnotatedPGNExportWorker,
    CsvImportWorker,
    HistoryPageWorker,
    HistoryRowWorker,
)


class HistoryView(QWidget):
    game_selected = pyqtSignal(object)  # Emits GameAnalysis object
    game_action_requested = pyqtSignal(object, str)  # Emits (GameAnalysis, action)
    game_deleted = pyqtSignal(str)
    batch_analysis_requested = pyqtSignal(object)  # list[str] in selection order
    batch_control_requested = pyqtSignal(str)  # pause | resume | cancel | dismiss
    batch_reorder_requested = pyqtSignal(object)  # list[str] in new order
    batch_remove_requested = pyqtSignal(str)  # game_id
    batch_up_next_refresh_requested = pyqtSignal()
    games_imported = pyqtSignal(int)
    history_cleared = pyqtSignal()
    open_imported_game = pyqtSignal(str, object)
    history_loaded = pyqtSignal()

    def __init__(self, config_manager=None):
        super().__init__()
        self.config_manager = config_manager
        self.history_manager = GameHistoryManager()
        self._import_worker: CsvImportWorker | None = None
        self._export_worker: AnnotatedPGNExportWorker | None = None
        self._export_toast: ToastHandle | None = None
        self.analyzing_game_id: str | None = None
        self._bulk_mode = False
        self._selected_games: dict[str, object] = {}
        self._batchable_count = 0
        self._batch_running = False
        self._batch_active_game_id: str | None = None
        self._batch_queued_ids: set[str] = set()
        self._batch_active_label = ""
        self._batch_position = 0
        self._batch_total = 0
        self._batch_move_current = 0
        self._batch_move_total = 0
        self._batch_game_eta: float | None = None
        self._batch_game_elapsed = 0.0
        self._batch_depth: int | None = None
        self._batch_elapsed = 0.0
        self._batch_eta: float | None = None
        self._batch_up_next: list = []
        self._batch_collapsed = False
        self._batch_state = ""
        self._batch_processed = 0
        self._pre_bulk_analysis_filter = ""
        self.usernames: list[str] = []
        self._total = 0
        self._loading_more = False
        self._loading_newer = False
        self._has_older = False
        self._has_newer = False
        self._needs_refresh = True
        self._revision = 0
        self._request_seq = 0
        self._active_page_request: dict | None = None
        self._active_page_worker: HistoryPageWorker | None = None
        self._active_query: GameQuery | None = None
        self._first_cursor = None
        self._next_cursor = None
        self._row_request_seq = 0
        self._row_workers: dict[int, HistoryRowWorker] = {}
        # Every keystroke triggers a query; coalesce instead.
        self._filter_debounce = Debouncer(self, interval=150)
        self._row_refresh_debounce = Debouncer(self, interval=200)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.layout = QVBoxLayout(self)
        self.layout.setContentsMargins(0, 0, 0, 0)
        self.layout.setSpacing(0)

        self.page_stack = QStackedWidget()
        Styles.apply_transparent(self.page_stack, borderless=False)
        self.layout.addWidget(self.page_stack)

        self.history_page = QWidget()
        Styles.apply_background(self.history_page)
        history_page_layout = QVBoxLayout(self.history_page)
        history_page_layout.setContentsMargins(0, 0, 0, 0)
        history_page_layout.setSpacing(0)

        # Header Bar Container (chrome owned by the global template)
        self.header_bar = QFrame()
        self.header_bar.setObjectName("HistoryHeaderBar")
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(24, 12, 24, 12)
        header_layout.setSpacing(8)

        # Title
        self.header_lbl = Label(tr("history.header.title"), role=TextRole.PAGE_TITLE)
        header_layout.addWidget(self.header_lbl)

        header_layout.addStretch()

        # Batch analysis is explicit: it only appears when at least two games
        # actually need engine time, and bulk mode selects the subset.
        self.btn_batch = Button(
            tr("history.header.batch_btn"),
            ButtonVariant.PRIMARY,
            icon="play-circle",
            on_click=self._on_batch_button_clicked,
            tooltip=tr("history.header.batch_tooltip"),
        )
        self.btn_batch.setAccessibleName(tr("history.header.batch_a11y"))
        self.btn_batch.setVisible(False)
        header_layout.addWidget(self.btn_batch)

        # Action Buttons in Top Header (Import, Export, Clear, Refresh)
        self.btn_import = Button(
            tr("history.header.import_btn"),
            ButtonVariant.FILLED,
            icon="file-import",
            tooltip=tr("history.header.import_tooltip"),
            on_click=self.import_games,
        )
        header_layout.addWidget(self.btn_import)

        self.btn_export = Button(
            tr("history.header.export_btn"),
            ButtonVariant.FILLED,
            icon="file-export",
            tooltip=tr("history.header.export_tooltip"),
        )
        self.export_menu = QMenu(self)
        self.export_csv_action = self.export_menu.addAction(tr("history.export.csv"))
        self.export_csv_action.setToolTip(tr("history.export.csv_tooltip"))
        self.export_csv_action.triggered.connect(self.export_games)
        self.export_pgn_action = self.export_menu.addAction(
            tr("dialog.report.export_pgn_title")
        )
        self.export_pgn_action.setToolTip(tr("history.export.pgn_tooltip"))
        self.export_pgn_action.triggered.connect(self.export_annotated_pgn)
        self._refresh_export_menu_icons()
        self.btn_export.setMenu(self.export_menu)
        header_layout.addWidget(self.btn_export)

        self.btn_cancel_export = Button(
            tr("history.header.cancel_export_btn"),
            ButtonVariant.OUTLINED,
            tooltip=tr("history.header.cancel_export_tooltip"),
            on_click=self._cancel_annotated_pgn_export,
        )
        self.btn_cancel_export.setVisible(False)
        header_layout.addWidget(self.btn_cancel_export)

        self.btn_clear = Button(
            tr("history.header.delete_all_btn"),
            ButtonVariant.DANGER,
            icon="trash-alt",
            tooltip=tr("history.header.delete_all_tooltip"),
            on_click=self.clear_history,
        )
        header_layout.addWidget(self.btn_clear)

        self.btn_refresh = Button(
            tr("history.header.refresh_btn"),
            ButtonVariant.FILLED,
            icon="sync-alt",
            tooltip=tr("history.header.refresh_tooltip"),
            on_click=self.load_history,
        )
        header_layout.addWidget(self.btn_refresh)

        history_page_layout.addWidget(self.header_bar)

        # Content Container Widget
        self.content_widget = QWidget()
        Styles.apply_background(self.content_widget)
        content_layout = QVBoxLayout(self.content_widget)
        content_layout.setContentsMargins(24, 16, 24, 16)
        content_layout.setSpacing(16)

        self.filter_bar = HistoryFilterBar()
        self.filter_bar.search_changed.connect(self._on_search_changed)
        self.filter_bar.filters_changed.connect(self.apply_filters)
        self.filter_bar.sort_changed.connect(self._on_sort_changed)
        content_layout.addWidget(self.filter_bar)
        self._alias_filter_controls()

        self.batch_selection_bar = BatchSelectionBar()
        self.batch_selection_bar.setVisible(False)
        self.batch_selection_bar.select_page_requested.connect(self._select_current_page)
        self.batch_selection_bar.clear_requested.connect(self._clear_batch_selection)
        self.batch_selection_bar.exit_requested.connect(self._exit_batch_mode)
        content_layout.addWidget(self.batch_selection_bar)

        self.batch_collapsed_bar = Button(
            "",
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            icon="chevron-down",
            on_click=self._expand_batch,
            tooltip=tr("history.batch.show_details_tooltip"),
        )
        self.batch_collapsed_bar.setAccessibleName(tr("history.batch.show_details_tooltip"))
        self.batch_collapsed_bar.setVisible(False)
        content_layout.addWidget(
            self.batch_collapsed_bar, 0, Qt.AlignmentFlag.AlignLeft
        )

        self.batch_queue_card = BatchQueueCard()
        self.batch_queue_card.pause_requested.connect(
            lambda: self.batch_control_requested.emit("pause")
        )
        self.batch_queue_card.resume_requested.connect(
            lambda: self.batch_control_requested.emit("resume")
        )
        self.batch_queue_card.cancel_requested.connect(
            lambda: self.batch_control_requested.emit("cancel")
        )
        self.batch_queue_card.dismiss_requested.connect(
            lambda: self.batch_control_requested.emit("dismiss")
        )
        self.batch_queue_card.reorder_requested.connect(self._on_batch_reordered)
        self.batch_queue_card.remove_requested.connect(
            self.batch_remove_requested.emit
        )
        self.batch_queue_card.up_next_refresh_requested.connect(
            self.batch_up_next_refresh_requested.emit
        )
        self.batch_queue_card.collapse_requested.connect(self._collapse_batch)
        content_layout.addWidget(self.batch_queue_card)

        # Game List
        self.game_list = GameListWidget()
        self.game_list.game_selected.connect(self.on_game_selected)
        self.game_list.game_action_requested.connect(self._on_game_action_requested)
        self.game_list.game_delete_requested.connect(self._on_game_delete_requested)
        self.game_list.favorite_toggled.connect(self._on_favorite_toggled)
        self.game_list.tags_requested.connect(self._on_tags_requested)
        self.game_list.tag_filter_requested.connect(
            self._on_tag_filter_requested
        )
        self.game_list.batch_selection_toggled.connect(self._on_batch_selection_toggled)
        self.game_list.load_more_requested.connect(self._load_more)
        self.game_list.load_newer_requested.connect(self._load_newer)
        # Keep the list usable when both Filter games and BatchQueueCard are open;
        # the outer scroll area absorbs vertical overflow without shrinking rows
        # or forcing MainWindow taller than the display.
        self.game_list.setMinimumHeight(340)
        content_layout.addWidget(self.game_list, stretch=1)
        self.apply_default_view_mode()

        self.content_scroll = QScrollArea()
        self.content_scroll.setWidgetResizable(True)
        self.content_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.content_scroll.setProperty("transparentScroll", True)
        self.content_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        SmoothScroll(self.content_scroll)
        self.content_scroll.setWidget(self.content_widget)
        history_page_layout.addWidget(self.content_scroll)

        self.import_view = GameImportView()
        self.import_view.back_requested.connect(self.close_import_workspace)
        self.import_view.open_game_requested.connect(self.open_imported_game.emit)
        self.import_view.games_added.connect(self._on_import_games_added)
        self.page_stack.addWidget(self.history_page)
        self.page_stack.addWidget(self.import_view)
        self.page_stack.setCurrentWidget(self.history_page)

        IconStyleManager.instance().style_changed.connect(
            self._on_icon_style_changed
        )

        # Data loads asynchronously when History becomes visible, so startup
        # never blocks on a synchronous History query.

    @property
    def games(self):
        """Light game rows currently loaded in the History list."""
        return self.game_list.games

    @games.setter
    def games(self, value):
        self.game_list.set_games(value)

    @property
    def is_loading(self) -> bool:
        """Whether a page query is currently in flight."""
        return self._active_page_request is not None

    def _alias_filter_controls(self) -> None:
        """Keep the established HistoryView control names for callers/tests."""
        self.search_input = self.filter_bar.search_input
        self.result_filter = self.filter_bar.result_filter
        self.type_filter = self.filter_bar.type_filter
        self.source_filter = self.filter_bar.source_filter
        self.analysis_filter = self.filter_bar.analysis_filter
        self.ownership_filter = self.filter_bar.ownership_filter
        self.favorite_filter = self.filter_bar.favorite_filter
        self.sort_dropdown = self.filter_bar.sort_dropdown
        self.btn_filters = self.filter_bar.btn_filters
        self.filter_panel = self.filter_bar.panel

    def show_import_workspace(self, batch: GameBatch) -> None:
        """Show a fetched/indexed batch in the import workspace."""
        if self._bulk_mode:
            self._exit_batch_mode()
        self.import_view.set_batch(batch)
        self.page_stack.setCurrentWidget(self.import_view)

    def close_import_workspace(self) -> None:
        """Return to the normal history list and release the batch."""
        self.import_view.clear()
        self.page_stack.setCurrentWidget(self.history_page)
        self.refresh_if_needed()

    def _on_import_games_added(self, inserted: int, _skipped: int) -> None:
        if inserted:
            self.mark_dirty()
            self.games_imported.emit(inserted)

    def _on_icon_style_changed(self, *_args) -> None:
        self._refresh_export_menu_icons()

    def _refresh_export_menu_icons(self):
        """Retint the export menu icons from the live palette."""
        color = Styles.COLOR_TEXT_SECONDARY
        self.export_csv_action.setIcon(icon_qicon("file-csv", color, 16))
        self.export_pgn_action.setIcon(icon_qicon("file-code", color, 16))

    def apply_default_view_mode(self):
        """Apply the Appearance default layout without overriding a manual toggle."""
        mode = "compact"
        if self.config_manager:
            mode = self.config_manager.history_view_mode
        if mode not in ("compact", "detailed"):
            mode = "compact"
        self.game_list.set_view_mode(mode)

    def set_analyzing_game_id(self, game_id: str | None):
        """Inform HistoryView of the game currently being analyzed."""
        self.analyzing_game_id = game_id
        if hasattr(self, "game_list"):
            self.game_list.set_analyzing_game_id(game_id)

    # ── Batch selection ───────────────────────────────────────────────────────

    def _on_batch_button_clicked(self) -> None:
        if self._bulk_mode:
            self._request_batch_start()
            return
        self._enter_batch_mode()

    def _enter_batch_mode(self) -> None:
        if self._bulk_mode or self._batch_running or self._batchable_count <= 1:
            return
        self._bulk_mode = True
        self._pre_bulk_analysis_filter = self.analysis_filter.value() or ""
        self.analysis_filter.set_value("", emit=False)
        self.analysis_filter.setEnabled(False)
        self.analysis_filter.setToolTip(
            tr("history.batch.filter_locked_tooltip")
        )
        self.batch_selection_bar.setVisible(True)
        self.batch_selection_bar.set_count(0)
        self.game_list.set_selection_mode(True, set(), rebuild=False)
        self._update_batch_button()
        self.apply_filters(clear_selection=False)

    def _exit_batch_mode(self) -> None:
        if not self._bulk_mode:
            return
        self._bulk_mode = False
        self._selected_games.clear()
        self.game_list.set_selection_mode(False, set(), rebuild=False)
        self.batch_selection_bar.setVisible(False)
        self.analysis_filter.setEnabled(True)
        self.analysis_filter.setToolTip("")
        self.analysis_filter.set_value(self._pre_bulk_analysis_filter, emit=False)
        self._pre_bulk_analysis_filter = ""
        self._update_batch_button()
        self.apply_filters(clear_selection=False)

    def _on_batch_selection_toggled(self, game, selected: bool) -> None:
        game_id = getattr(game, "game_id", None)
        if not game_id:
            return
        if selected:
            self._selected_games[game_id] = game
        else:
            self._selected_games.pop(game_id, None)
        self.batch_selection_bar.set_count(len(self._selected_games))
        self._update_batch_button()

    def _select_current_page(self) -> None:
        for game in self.game_list.page_games(self._page_size()):
            game_id = getattr(game, "game_id", None)
            if game_id:
                self._selected_games[game_id] = game
        self.game_list.set_selected_ids(set(self._selected_games))
        self.batch_selection_bar.set_count(len(self._selected_games))
        self._update_batch_button()

    def _clear_batch_selection(self) -> None:
        self._selected_games.clear()
        self.game_list.set_selected_ids(set())
        self.batch_selection_bar.set_count(0)
        self._update_batch_button()

    def _update_selection_bar_page(self) -> None:
        if not self._bulk_mode:
            return
        self.batch_selection_bar.set_page_available(
            bool(self.game_list.page_games(self._page_size()))
        )

    def _refresh_batch_availability(self) -> None:
        """Refresh the batch button from the latest off-thread count."""
        self._update_batch_button()

    def _update_batch_button(self) -> None:
        if self._batch_running:
            self.btn_batch.setVisible(True)
            self.btn_batch.setText(tr("history.batch.running_btn"))
            self.btn_batch.setEnabled(False)
            return
        if self._bulk_mode:
            count = len(self._selected_games)
            self.btn_batch.setVisible(True)
            if count > 0:
                self.btn_batch.setText(
                    trn("history.batch.analyze_count_btn", count, count=count)
                )
            else:
                self.btn_batch.setText(tr("history.batch.analyze_none_btn"))
            self.btn_batch.setEnabled(count > 0)
            return
        visible = self._batchable_count > 1
        self.btn_batch.setVisible(visible)
        self.btn_batch.setText(tr("history.header.batch_btn"))
        self.btn_batch.setEnabled(visible)

    def _request_batch_start(self) -> None:
        selected_ids = list(self._selected_games)
        if not selected_ids:
            return
        try:
            rows = self.history_manager.fetch_game_rows_by_ids(selected_ids)
        except Exception as e:
            logger.error(f"Failed to prepare batch selection: {e}")
            ToastManager.error(self, tr("toast.batch.prepare_failed", error=e))
            return

        by_id = {row.get("id"): row for row in rows}
        for game_id in [gid for gid in selected_ids if gid not in by_id]:
            self._selected_games.pop(game_id, None)
        self.game_list.set_selected_ids(set(self._selected_games))
        self.batch_selection_bar.set_count(len(self._selected_games))
        self._update_batch_button()

        valid_ids = [game_id for game_id in selected_ids if game_id in by_id]
        if not valid_ids:
            ToastManager.warning(self, tr("toast.batch.games_missing"))
            return

        analyze = resume = skip = 0
        for game_id in valid_ids:
            status = str(by_id[game_id].get("analysis_status") or "").strip().lower()
            if status == "completed":
                skip += 1
            elif status == "paused":
                resume += 1
            else:
                analyze += 1

        message = trn(
            "dialog.batch.start_message",
            len(valid_ids),
            analyze=analyze,
            resume=resume,
            skip=skip,
        )
        if not confirm_dialog(
            self,
            tr("dialog.batch.start_title"),
            message,
            confirm_label=tr("dialog.batch.start_confirm"),
            danger=False,
        ):
            return
        self.batch_analysis_requested.emit(valid_ids)

    def on_batch_started(self, batch) -> None:
        """Close bulk selection and reflect the new running queue."""
        self._bulk_mode = False
        self._selected_games.clear()
        self.game_list.set_selection_mode(False, set(), rebuild=False)
        self.batch_selection_bar.setVisible(False)
        self.analysis_filter.setEnabled(True)
        self.analysis_filter.setToolTip("")
        if self._pre_bulk_analysis_filter:
            self.analysis_filter.set_value(self._pre_bulk_analysis_filter, emit=False)
        self._pre_bulk_analysis_filter = ""
        self._batch_total = batch.total
        self._batch_state = batch.state
        self._batch_processed = batch.summary().processed
        self._batch_collapsed = False
        self.batch_collapsed_bar.setVisible(False)
        self._batch_active_label = ""
        self._batch_move_current = 0
        self._batch_move_total = 0
        self._batch_game_eta = None
        self._batch_game_elapsed = 0.0
        self._batch_elapsed = max(0.0, float(batch.elapsed_seconds or 0.0))
        self._batch_eta = None
        self._batch_up_next = []
        self.set_batch_running(
            True,
            active_game_id=None,
            queued_ids={item.game_id for item in batch.pending_items()},
        )
        self.batch_queue_card.show_batch(
            batch,
            active_label="",
            position=1,
            elapsed_seconds=self._batch_elapsed,
            eta_seconds=self._batch_eta,
        )
        self.apply_filters(clear_selection=False)

    def set_batch_running(
        self,
        running: bool,
        active_game_id: str | None = None,
        queued_ids: set[str] | None = None,
    ) -> None:
        """Lock/restore History actions for a running batch."""
        self._batch_running = bool(running)
        self._batch_active_game_id = active_game_id if running else None
        self._batch_queued_ids = set(queued_ids or ()) if running else set()
        if running:
            self.game_list.set_batch_runtime(
                active_game_id,
                self._batch_position,
                self._batch_total,
                self._batch_queued_ids,
                locked=True,
            )
        else:
            self.game_list.clear_batch_runtime()
        self.btn_clear.setEnabled(not running)
        self._update_batch_button()
        if not running:
            self._refresh_batch_availability()

    def set_batch_active(
        self,
        game_id: str,
        label: str,
        position: int,
        total: int,
        queued_ids: set[str],
        batch=None,
        total_moves: int = 0,
        depth: int | None = None,
        up_next: list | None = None,
    ) -> None:
        self._batch_active_game_id = game_id
        self._batch_active_label = label
        self._batch_position = int(position)
        self._batch_total = int(total)
        self._batch_queued_ids = set(queued_ids)
        self._batch_move_current = 0
        self._batch_move_total = max(0, int(total_moves))
        self._batch_game_eta = None
        self._batch_game_elapsed = 0.0
        if depth is not None:
            self._batch_depth = int(depth)
        if up_next is not None:
            self._batch_up_next = list(up_next)
        self.game_list.set_batch_runtime(
            game_id,
            self._batch_position,
            self._batch_total,
            self._batch_queued_ids,
            locked=True,
        )
        if batch is not None:
            self.batch_queue_card.show_batch(
                batch,
                active_label=label,
                position=self._batch_position,
                move_total=self._batch_move_total,
                elapsed_seconds=self._batch_elapsed,
                eta_seconds=self._batch_eta,
                game_elapsed_seconds=self._batch_game_elapsed,
                depth=self._batch_depth,
                reveal=not self._batch_collapsed,
            )
            if self._batch_collapsed:
                self._update_collapsed_bar()

    def update_batch_move_progress(
        self,
        current: int,
        total: int,
        game_eta: float | None = None,
        game_elapsed: float | None = None,
    ) -> None:
        self._batch_move_current = max(0, int(current))
        self._batch_move_total = max(0, int(total))
        self._batch_game_eta = game_eta
        if game_elapsed is not None:
            self._batch_game_elapsed = max(0.0, float(game_elapsed))
        self.batch_queue_card.set_move_progress(
            self._batch_move_current,
            self._batch_move_total,
            game_eta,
            self._batch_game_elapsed,
        )

    def set_batch_up_next(self, entries: list) -> None:
        self._batch_up_next = list(entries)
        self.batch_queue_card.set_up_next(entries)

    def remove_batch_up_next(self, game_id: str) -> None:
        self._batch_up_next = [
            entry for entry in self._batch_up_next if entry.game_id != game_id
        ]
        self.batch_queue_card.remove_up_next(game_id)

    def _collapse_batch(self) -> None:
        if self.batch_queue_card.isHidden():
            return
        self._batch_collapsed = True
        self.batch_queue_card.setVisible(False)
        self._update_collapsed_bar()
        self.batch_collapsed_bar.setVisible(True)

    def _expand_batch(self) -> None:
        if not self._batch_collapsed:
            return
        self._batch_collapsed = False
        self.batch_collapsed_bar.setVisible(False)
        self.batch_queue_card.setVisible(True)

    def _update_collapsed_bar(self) -> None:
        if not self._batch_collapsed:
            return
        total = max(0, self._batch_total)
        processed = min(self._batch_processed, total)
        percent = round(100 * processed / max(1, total))
        if self._batch_state == BATCH_PAUSED:
            text = tr(
                "history.batch.collapsed.paused",
                processed=processed,
                total=total,
                percent=percent,
            )
        elif self._batch_state == BATCH_COMPLETED:
            text = tr(
                "history.batch.collapsed.complete",
                processed=processed,
                total=total,
            )
        elif self._batch_state == BATCH_CANCELLED:
            text = tr(
                "history.batch.collapsed.cancelled",
                processed=processed,
                total=total,
            )
        elif self._batch_state == BATCH_FAILED:
            text = tr(
                "history.batch.collapsed.stopped",
                processed=processed,
                total=total,
            )
        else:
            parts = [
                tr(
                    "history.batch.collapsed.running",
                    processed=processed,
                    total=total,
                    percent=percent,
                )
            ]
            if self._batch_eta is not None:
                parts.append(
                    tr(
                        "history.batch.collapsed.eta",
                        eta=format_clock(
                            self._batch_eta, pad_minutes=True, round_seconds=True
                        ),
                    )
                )
            text = " · ".join(parts)
        self.batch_collapsed_bar.setText(text)

    def _on_batch_reordered(self, game_ids) -> None:
        by_id = {entry.game_id: entry for entry in self._batch_up_next}
        numbers = sorted(entry.number for entry in self._batch_up_next if entry.number)
        if len(numbers) != len(game_ids):
            numbers = list(range(1, len(game_ids) + 1))
        ordered = []
        for game_id, number in zip(game_ids, numbers, strict=True):
            entry = by_id.get(game_id)
            if entry is not None:
                ordered.append(
                    UpNextEntry(
                        entry.game_id,
                        entry.label,
                        entry.moves,
                        entry.eta_seconds,
                        number,
                    )
                )
        self._batch_up_next = ordered
        self.batch_reorder_requested.emit(game_ids)

    def set_batch_timing(self, elapsed: float, eta: float | None) -> None:
        self._batch_elapsed = max(0.0, float(elapsed))
        self._batch_eta = eta
        self.batch_queue_card.set_timing(self._batch_elapsed, eta)
        self._update_collapsed_bar()

    def set_batch_queue(
        self,
        batch,
        *,
        active_label: str = "",
        position: int | None = None,
        move_current: int | None = None,
        move_total: int | None = None,
    ) -> None:
        self._batch_total = batch.total
        summary = batch.summary()
        self._batch_state = batch.state
        self._batch_processed = summary.processed
        self._batch_active_label = active_label or self._batch_active_label
        if position is not None:
            self._batch_position = int(position)
        if move_current is not None:
            self._batch_move_current = max(0, int(move_current))
        if move_total is not None:
            self._batch_move_total = max(0, int(move_total))
        if self._batch_elapsed <= 0 and batch.elapsed_seconds > 0:
            self._batch_elapsed = float(batch.elapsed_seconds)
        if batch.state == "running":
            self._batch_running = True
            self._batch_queued_ids = {
                item.game_id for item in batch.pending_items()
            }
            self.set_batch_running(
                True,
                self._batch_active_game_id,
                self._batch_queued_ids,
            )
        else:
            self.set_batch_running(False)
            self._batch_queued_ids = set()
            self._batch_eta = None
            self._batch_game_eta = None
        self.batch_queue_card.show_batch(
            batch,
            active_label=self._batch_active_label,
            position=self._batch_position,
            move_current=self._batch_move_current,
            move_total=self._batch_move_total,
            elapsed_seconds=self._batch_elapsed,
            eta_seconds=self._batch_eta,
            game_elapsed_seconds=self._batch_game_elapsed,
            depth=self._batch_depth,
            reveal=not self._batch_collapsed,
        )
        self._update_collapsed_bar()

    def refresh_batch_queue(self) -> None:
        """Reload the persisted card without starting any work."""
        try:
            batch = self.history_manager.get_analysis_batch()
        except Exception as e:
            logger.debug(f"Failed to load batch queue: {e}")
            return
        if batch is None:
            self.hide_batch_queue()
            return
        self.set_batch_queue(batch, active_label=self._batch_active_label)

    def hide_batch_queue(self) -> None:
        self.batch_queue_card.hide_card()
        self.set_batch_running(False)
        self._batch_active_label = ""
        self._batch_position = 0
        self._batch_total = 0
        self._batch_move_current = 0
        self._batch_move_total = 0
        self._batch_game_eta = None
        self._batch_game_elapsed = 0.0
        self._batch_depth = None
        self._batch_elapsed = 0.0
        self._batch_eta = None
        self._batch_up_next = []
        self._batch_collapsed = False
        self._batch_state = ""
        self._batch_processed = 0
        self.batch_collapsed_bar.setVisible(False)

    @property
    def needs_refresh(self) -> bool:
        """Whether underlying history data has changed since the last reload."""
        return self._needs_refresh

    def mark_dirty(self) -> None:
        """Mark history stale so the next visit reloads from storage."""
        self._needs_refresh = True

    def refresh_if_needed(self) -> None:
        """Reload from storage only when marked dirty."""
        if self._needs_refresh:
            self.load_history()

    def load_history(self):
        """Reload the current query from the first page, keeping the reader's place."""
        self.filter_bar.set_available_tags(self._tag_entries())
        self._reload(preserve_position=True)

    def apply_filters(self, clear_selection: bool = True):
        """Re-run the query from the first page after a filter or sort change."""
        if clear_selection and self._bulk_mode:
            self._clear_batch_selection()
        self._reload(preserve_position=False)

    def _on_search_changed(self):
        # Clear before the debounce so a hidden selection can never be run.
        if self._bulk_mode:
            self._clear_batch_selection()
        self._filter_debounce.call(self.apply_filters)

    def _on_sort_changed(self):
        self.apply_filters(clear_selection=False)

    # ── Query + paging ────────────────────────────────────────────────────────

    _DETAILED_PAGE_SIZE = 30
    _COMPACT_PAGE_SIZE = 30

    def _page_size(self) -> int:
        """Cards are taller than rows, so the page size follows the view mode."""
        if self.game_list.view_mode == "detailed":
            return self._DETAILED_PAGE_SIZE
        return self._COMPACT_PAGE_SIZE

    def _current_query(self) -> GameQuery:
        """Translate the filter controls into a single database query."""
        return GameQuery(
            search=self.filter_bar.search_text(),
            result=self.result_filter.current_value() or "",
            analysis_status=(
                "" if self._bulk_mode else (self.analysis_filter.value() or "")
            ),
            ownership=self.ownership_filter.value() or "",
            speed=self.type_filter.current_value() or "",
            source=self.source_filter.current_value() or "",
            batchable_only=self._bulk_mode,
            favorite_only=self.favorite_filter.value() == FAVORITE_ONLY,
            tag_names=self.filter_bar.tag_names(),
            tag_match=self.filter_bar.tag_match(),
            sort=self.sort_dropdown.current_value() or "newest",
            usernames=tuple(self.usernames),
            limit=self._page_size(),
            offset=0,
        )

    def _refresh_usernames(self):
        if not self.config_manager:
            self.usernames = []
            return
        chesscom = self.config_manager.chesscom_username
        lichess = self.config_manager.lichess_username
        self.usernames = [u for u in [chesscom, lichess] if u]

    def _start_page_load(
        self,
        query: GameQuery,
        *,
        kind: str,
        mode: str,
        cursor=None,
        anchor_id: str | None = None,
        include_total: bool = False,
        include_aux_total: bool = False,
        anchor: tuple[str, int] | None = None,
        retry: Callable[[], None] | None = None,
    ) -> None:
        """Start one revision-tagged page request off the GUI thread."""
        if self._active_page_worker is not None:
            self._active_page_worker.cancel()
        self._request_seq += 1
        request_id = self._request_seq
        worker = HistoryPageWorker(
            self.history_manager,
            query,
            request_id=request_id,
            cursor=cursor,
            mode=mode,
            anchor_id=anchor_id,
            include_total=include_total,
            include_aux_total=include_aux_total,
        )
        self._active_page_request = {
            "id": request_id,
            "revision": self._revision,
            "kind": kind,
            "anchor": anchor,
            "retry": retry,
        }
        self._active_page_worker = worker
        worker.page_loaded.connect(self._on_page_loaded)
        worker.page_failed.connect(self._on_page_failed)
        worker.finished.connect(
            lambda w=worker, rid=request_id: self._cleanup_page_worker(w, rid)
        )
        register_worker(worker)
        worker.start()

    def _cleanup_page_worker(
        self, worker: HistoryPageWorker, request_id: int
    ) -> None:
        if self._active_page_worker is worker:
            self._active_page_worker = None
        remove_worker(worker)
        logger.debug("History page worker %s finished", request_id)

    def _reload(self, preserve_position: bool):
        """Reload the current query asynchronously, preserving the scroll anchor."""
        self._filter_debounce.cancel()
        self._refresh_usernames()
        query = self._current_query()
        anchor = self.game_list.top_anchor() if preserve_position else None
        self._revision += 1
        self._active_query = query
        self._loading_more = False
        self._loading_newer = False
        self._has_older = False
        self._has_newer = False
        self._first_cursor = None
        self._next_cursor = None
        self.game_list.finish_loading()
        mode = "around" if anchor is not None else "first"
        self._start_page_load(
            query,
            kind="initial",
            mode=mode,
            anchor_id=anchor[0] if anchor is not None else None,
            include_total=True,
            include_aux_total=True,
            anchor=anchor if mode == "around" else None,
            retry=lambda preserve=preserve_position: self._reload(preserve),
        )

    def _on_page_loaded(self, request_id: int, page) -> None:
        request = self._active_page_request
        if request is None or request["id"] != request_id:
            return
        self._active_page_request = None
        if request["revision"] != self._revision:
            return
        kind = request["kind"]
        self.game_list.finish_loading()
        self._loading_more = False
        self._loading_newer = False

        if kind == "initial":
            total = int(page.total or 0)
            self._total = total
            self.filter_bar.set_result_count(total)
            self._first_cursor = page.first_cursor
            self._next_cursor = page.next_cursor
            self._has_older = bool(page.has_older)
            self._has_newer = bool(page.has_newer)
            if page.aux_total is not None:
                self._batchable_count = int(page.aux_total)
            games = list(page.rows)
            self.game_list.reset(total, self.usernames)
            self.game_list.set_has_older(self._has_older)
            self.game_list.set_has_newer(self._has_newer)
            self.game_list.append_rows(games)
            anchor = request.get("anchor")
            if anchor is not None and page.anchor_found:
                self.game_list.restore_anchor(anchor)
            self._update_empty_state()
            self._update_selection_bar_page()
            self._refresh_batch_availability()
            self._needs_refresh = False
            self.history_loaded.emit()
        elif kind == "older":
            self._next_cursor = page.next_cursor
            self._has_older = bool(page.has_older)
            games = list(page.rows)
            if games:
                self.game_list.append_rows(games)
            else:
                self.game_list.finish_loading()
            self.game_list.set_has_older(self._has_older)
            self._update_selection_bar_page()
        elif kind == "newer":
            self._first_cursor = page.first_cursor
            self._has_newer = bool(page.has_newer)
            games = list(page.rows)
            if games:
                self.game_list.prepend_rows(games)
            else:
                self.game_list.finish_loading()
            self.game_list.set_has_newer(self._has_newer)

    def _on_page_failed(self, request_id: int, error: str) -> None:
        request = self._active_page_request
        if request is None or request["id"] != request_id:
            return
        self._active_page_request = None
        if request["revision"] != self._revision:
            return
        logger.error("Failed to load history: %s", error)
        self.game_list.finish_loading()
        self._loading_more = False
        self._loading_newer = False
        if request["kind"] == "initial":
            self._needs_refresh = True

    def _update_empty_state(self) -> None:
        if self._total > 0:
            self.game_list.show_list()
            return
        if self._bulk_mode:
            if self.filter_bar.filters_active():
                self.game_list.show_empty(
                    tr("empty.history.no_matching_batch"),
                    tr("empty.history.clear_filters"),
                    self.filter_bar.reset_filters,
                )
            else:
                self.game_list.show_empty(
                    tr("empty.history.no_games_needing_analysis"),
                    tr("empty.history.exit_selection"),
                    lambda: self._exit_batch_mode(),
                )
            return
        if self.filter_bar.filters_active():
            self.game_list.show_empty(
                tr("empty.history.no_matching_search"),
                tr("empty.history.clear_filters"),
                self.filter_bar.reset_filters,
            )
        else:
            self.game_list.show_empty(
                tr("empty.history.no_games_yet")
            )

    def _page_request_blocks_paging(self) -> bool:
        return (
            self._active_page_request is not None
            and self._active_page_request.get("kind") == "initial"
        )

    def _load_more(self):
        """Append the next cursor page when the list nears its end."""
        if (
            self._loading_more
            or self._loading_newer
            or self._page_request_blocks_paging()
        ):
            return
        loaded = len(self.game_list.games)
        if not self._has_older or loaded >= self._total:
            self.game_list.finish_loading()
            return
        if self._next_cursor is None:
            self._has_older = False
            self.game_list.set_has_older(False)
            self.game_list.finish_loading()
            return
        query = self._active_query or self._current_query()
        self._loading_more = True
        self._start_page_load(
            query,
            kind="older",
            mode="after",
            cursor=self._next_cursor,
            retry=self._load_more,
        )

    def _load_newer(self):
        """Prepend the next newer cursor page when scrolling back to the top."""
        if (
            self._loading_newer
            or self._loading_more
            or self._page_request_blocks_paging()
        ):
            return
        if not self._has_newer:
            self.game_list.finish_loading()
            return
        if self._first_cursor is None:
            self._has_newer = False
            self.game_list.set_has_newer(False)
            self.game_list.finish_loading()
            return
        query = self._active_query or self._current_query()
        self._loading_newer = True
        self._start_page_load(
            query,
            kind="newer",
            mode="before",
            cursor=self._first_cursor,
            retry=self._load_newer,
        )

    def _on_game_delete_requested(self, game_id: str) -> None:
        if self._batch_active_game_id == game_id:
            ToastManager.warning(
                self, tr("toast.history.delete_blocked_by_batch")
            )
            return

        if not confirm_dialog(
            self,
            tr("dialog.history.delete_game_title"),
            tr("dialog.history.delete_game_message"),
            confirm_label=tr("action.delete"),
        ):
            return
        try:
            self.history_manager.delete_game(game_id)
        except Exception as e:
            logger.error(f"Failed to delete game {game_id}: {e}")
            ToastManager.error(self, tr("toast.history.delete_failed", error=e))
            return
        self._on_game_deleted(game_id)

    @staticmethod
    def _is_batchable_game(game) -> bool:
        if game is None:
            return False
        status = str(getattr(game, "status", "") or "").strip().lower()
        if not status:
            summary = getattr(game, "summary", None)
            if isinstance(summary, dict):
                status = str(summary.get("analysis_status") or "").strip().lower()
        return status in BATCHABLE_GAME_STATUSES

    def _on_favorite_toggled(self, game_id: str, favorite: bool) -> None:
        """Persist the star toggle and keep the active filter result coherent."""
        favorite = bool(favorite)
        try:
            updated = self.history_manager.set_favorite(game_id, favorite)
        except Exception as exc:
            logger.error("Failed to update favorite for %s: %s", game_id, exc)
            updated = False
        if not updated:
            ToastManager.error(self, tr("toast.history.favorite_failed"))
            self.game_list.set_row_favorite(game_id, not favorite)
            return
        self.game_list.set_row_favorite(game_id, favorite)
        if (
            self._active_query is not None
            and self._active_query.favorite_only
            and not favorite
        ):
            removed = self.game_list.remove_row(game_id)
            if removed:
                self._total = self.game_list.total_count
            else:
                self._total = max(0, self._total - 1)
                self.game_list.set_total(self._total)
            self.filter_bar.set_result_count(self._total)
            self._selected_games.pop(game_id, None)
            self.game_list.set_selected_ids(set(self._selected_games))
            self.batch_selection_bar.set_count(len(self._selected_games))
            self._update_empty_state()
            self._update_selection_bar_page()
            if (
                removed
                and len(self.game_list.games) < self._total
                and self._has_older
            ):
                self._load_more()

    def _tag_entries(self) -> list[dict]:
        try:
            return list(self.history_manager.list_tags())
        except Exception as exc:
            logger.debug("Failed to load tags: %s", exc)
            return []

    def _query_uses_tags(self) -> bool:
        query = self._active_query
        return bool(query and (query.tag_names or query.search))

    def _on_tag_filter_requested(self, tag: str) -> None:
        self.filter_bar.set_tag_filter((tag,), TAG_MATCH_ALL, emit=True)

    def _open_tag_picker(self, panel: TagPickerPanel, title: str, description: str):
        manager = OverlayManager.for_window(self)
        card = manager.create_card(
            title=title,
            description=description,
            max_width=520,
        )
        card.set_content(panel)
        card.close_requested.connect(panel.flush_pending)
        card.add_cleanup(panel.flush_pending)
        card.set_initial_focus(panel.input)
        manager.open(card)
        return card

    def _on_tags_requested(self, game_id: str) -> None:
        game = next(
            (
                candidate
                for candidate in self.game_list.games
                if getattr(candidate, "game_id", None) == game_id
            ),
            None,
        )
        if game is None:
            return
        entries = self._tag_entries()
        self.filter_bar.set_available_tags(entries)
        panel = TagPickerPanel(
            entries,
            getattr(game, "tags", ()),
        )
        panel.tags_changed.connect(
            lambda tags, panel=panel, game_id=game_id: self._save_game_tags(
                game_id, panel, tags
            )
        )
        panel.delete_requested.connect(
            lambda name, panel=panel: self._delete_tag(name, panel)
        )
        panel.tag_create_requested.connect(
            lambda name, panel=panel: self._create_tag_for_panel(name, panel)
        )
        panel.limit_reached.connect(lambda _name: self._show_tag_limit_toast())
        self._open_tag_picker(
            panel,
            tr("history.tags.dialog_title"),
            tr("history.tags.dialog_description"),
        )

    def _show_tag_limit_toast(self) -> None:
        ToastManager.warning(
            self, tr("toast.history.tag_limit", count=MAX_TAGS_PER_GAME)
        )

    def _create_tag_for_panel(self, name: str, panel: TagPickerPanel) -> None:
        try:
            created = self.history_manager.create_tag(name)
        except Exception as exc:
            logger.error("Failed to create tag %s: %s", name, exc)
            created = ""
        if not created:
            ToastManager.error(self, tr("toast.history.tags_failed"))
            return
        entries = self._tag_entries()
        self.filter_bar.set_available_tags(entries)
        panel.set_state(entries, panel.selected_tags())

    def _save_game_tags(
        self, game_id: str, panel: TagPickerPanel, tags
    ) -> None:
        clean_tags = tuple(str(tag) for tag in (tags or ()))
        try:
            updated = self.history_manager.set_game_tags(game_id, clean_tags)
        except Exception as exc:
            logger.error("Failed to update tags for %s: %s", game_id, exc)
            updated = False
        if not updated:
            ToastManager.error(self, tr("toast.history.tags_failed"))
            self._refresh_panel_from_db(game_id, panel)
            return
        if self._query_uses_tags():
            self._row_refresh_debounce.call(
                lambda: self._reload(preserve_position=True)
            )
        else:
            self.game_list.set_row_tags(game_id, clean_tags)
        entries = self._tag_entries()
        self.filter_bar.set_available_tags(entries)
        panel.set_state(entries, clean_tags)

    def _refresh_panel_from_db(self, game_id: str, panel: TagPickerPanel) -> None:
        try:
            row = self.history_manager.fetch_game_row(game_id)
        except Exception as exc:
            logger.debug("Failed to reload tags for %s: %s", game_id, exc)
            row = None
        tags = tuple(row.get("tags", ())) if row else ()
        entries = self._tag_entries()
        self.filter_bar.set_available_tags(entries)
        panel.set_state(entries, tags)

    def _delete_tag(self, name: str, panel: TagPickerPanel | None = None) -> None:
        try:
            result = self.history_manager.delete_tag(name)
        except Exception as exc:
            logger.error("Failed to delete tag %s: %s", name, exc)
            result = None
        if result is None or not result.deleted:
            ToastManager.error(self, tr("toast.history.tags_failed"))
            if panel is not None:
                panel.set_state(self._tag_entries(), panel.selected_tags())
            return
        target = result.name.casefold()
        for game in list(self.game_list.games):
            existing = getattr(game, "tags", ()) or ()
            if not any(str(tag).casefold() == target for tag in existing):
                continue
            remaining = tuple(
                tag for tag in existing if str(tag).casefold() != target
            )
            self.game_list.set_row_tags(str(game.game_id), remaining)
        entries = self._tag_entries()
        self.filter_bar.set_available_tags(entries)
        filter_names = self.filter_bar.tag_names()
        if any(tag.casefold() == target for tag in filter_names):
            self.filter_bar.set_tag_filter(
                tuple(tag for tag in filter_names if tag.casefold() != target),
                self.filter_bar.tag_match(),
                emit=True,
            )
        if panel is not None:
            remaining_selected = tuple(
                tag
                for tag in panel.selected_tags()
                if str(tag).casefold() != target
            )
            panel.set_state(entries, remaining_selected)
        if self._query_uses_tags():
            self._row_refresh_debounce.call(
                lambda: self._reload(preserve_position=True)
            )

    def _on_game_deleted(self, game_id: str):
        """Keep paging and batch selection state in sync after a delete."""
        deleted_game = next(
            (
                game
                for game in self.game_list.games
                if getattr(game, "game_id", None) == game_id
            ),
            None,
        )
        removed = self.game_list.remove_row(game_id)
        if removed:
            self._total = self.game_list.total_count
            if self._is_batchable_game(deleted_game):
                self._batchable_count = max(0, self._batchable_count - 1)
        else:
            self._total = max(0, self._total - 1)
            self.game_list.set_total(self._total)
        self.filter_bar.set_result_count(self._total)
        self._selected_games.pop(game_id, None)
        self._batch_queued_ids.discard(game_id)
        self.game_list.set_selected_ids(set(self._selected_games))
        self.batch_selection_bar.set_count(len(self._selected_games))
        self._refresh_batch_availability()
        self.game_deleted.emit(game_id)
        if removed and len(self.game_list.games) < self._total and self._has_older:
            self._load_more()
        else:
            self._update_empty_state()
        self._update_selection_bar_page()
        try:
            if self.history_manager.get_analysis_batch() is not None:
                self.refresh_batch_queue()
        except Exception as e:
            logger.debug(f"Failed to refresh batch queue after delete: {e}")

    def refresh_game(self, game_id: str | None):
        """Fetch one changed row off-thread and patch or refresh its membership."""
        if not game_id:
            return
        self._row_request_seq += 1
        request_id = self._row_request_seq
        worker = HistoryRowWorker(
            self.history_manager,
            str(game_id),
            request_id=request_id,
            include_aux_total=not self._batch_running,
        )
        self._row_workers[request_id] = worker
        worker.row_loaded.connect(self._on_row_loaded)
        worker.row_failed.connect(self._on_row_failed)
        worker.finished.connect(
            lambda w=worker, rid=request_id: self._cleanup_row_worker(w, rid)
        )
        register_worker(worker)
        worker.start()

    def _cleanup_row_worker(
        self, worker: HistoryRowWorker, request_id: int
    ) -> None:
        self._row_workers.pop(request_id, None)
        remove_worker(worker)

    def _on_row_loaded(
        self,
        request_id: int,
        game_id: str,
        game,
        aux_total,
    ) -> None:
        if aux_total is not None:
            self._batchable_count = int(aux_total)
            self._update_batch_button()
        if game is None:
            return
        loaded = self.game_list.update_row(game_id, game)
        if not loaded:
            self.mark_dirty()
            return
        query = self._active_query
        membership_sensitive = bool(
            query
            and (
                query.analysis_status
                or query.batchable_only
                or query.favorite_only
                or query.sort in {"most_moves", "fewest_moves"}
            )
        )
        if membership_sensitive:
            self._row_refresh_debounce.call(
                lambda: self._reload(preserve_position=True)
            )

    def _on_row_failed(self, request_id: int, game_id: str, error: str) -> None:
        logger.debug("Failed to refresh history row %s: %s", game_id, error)


    def on_game_selected(self, game):
        self.game_selected.emit(self._full_game(game))

    def _on_game_action_requested(self, game, action: str):
        self.game_action_requested.emit(self._full_game(game), action)

    def _full_game(self, game):
        """Hydrate a list row into the complete record before handing it out.

        List rows intentionally carry only metadata and summary (no moves, no
        pgn), so anything that opens a game needs the full record loaded for
        that one id — never for the whole page.
        """
        game_id = getattr(game, "game_id", None)
        if not game_id or game.moves or game.pgn_content:
            return game
        try:
            full = self.history_manager.get_game_analysis(game_id)
        except Exception as e:
            logger.error(f"Failed to hydrate game {game_id}: {e}")
            return game
        return full or game

    def clear_history(self):
        if self._batch_running:
            ToastManager.warning(
                self, tr("toast.history.clear_blocked_by_batch")
            )
            return

        if confirm_dialog(
            self,
            tr("dialog.history.delete_all_title"),
            tr("dialog.history.delete_all_message"),
            confirm_label=tr("dialog.history.delete_all_confirm"),
        ):
            self.history_manager.clear_history()
            logger.info("Deleted all games from history via UI")
            self.hide_batch_queue()
            self.history_cleared.emit()
            self.load_history()

    def export_games(self):
        try:
            import csv

            from PyQt6.QtWidgets import QFileDialog

            file_name, _ = QFileDialog.getSaveFileName(
                self,
                tr("dialog.history.export_csv_title"),
                "games.csv",
                tr("dialog.history.export_csv_filter"),
            )
            if not file_name:
                return

            query = self._current_query()
            total = self.history_manager.count_games(query)
            if not total:
                ToastManager.warning(self, tr("toast.export.no_games"))
                return

            exported_count = 0
            with open(file_name, mode="w", newline="", encoding="utf-8") as csvfile:
                writer = csv.DictWriter(csvfile, fieldnames=GAME_CSV_COLUMNS)
                writer.writeheader()

                for game_dict in self.history_manager.iter_games_for_export(query):
                    row = {
                        k: game_dict.get(k) if game_dict.get(k) is not None else ""
                        for k in GAME_CSV_COLUMNS
                    }
                    writer.writerow(row)
                    exported_count += 1

            logger.info(f"Exported {exported_count} games to {file_name}")
            ToastManager.success(
                self, trn("toast.export.csv_done", exported_count)
            )

        except Exception as e:
            logger.error(f"Export failed: {e}")
            ToastManager.error(self, tr("toast.export.failed", error=e))

    def export_annotated_pgn(self):
        if self._export_worker is not None:
            return

        try:
            from PyQt6.QtWidgets import QFileDialog

            file_name, _ = QFileDialog.getSaveFileName(
                self,
                tr("dialog.report.export_pgn_title"),
                "games.pgn",
                tr("dialog.report.export_pgn_filter"),
            )
            if not file_name:
                return
            if not Path(file_name).suffix:
                file_name = f"{file_name}.pgn"

            self.btn_export.setEnabled(False)
            self.btn_cancel_export.setVisible(True)
            self._export_toast = ToastManager.loading(
                self, tr("toast.export.pgn_loading"), show_progress=True
            )
            worker = AnnotatedPGNExportWorker(
                self.history_manager,
                file_name,
                self._current_query(),
            )
            self._export_worker = worker
            worker.exported.connect(self._on_annotated_pgn_exported)
            worker.progress.connect(self._on_annotated_pgn_export_progress)
            worker.cancelled.connect(self._on_annotated_pgn_export_cancelled)
            worker.error.connect(self._on_annotated_pgn_export_error)
            worker.finished.connect(lambda: remove_worker(worker))
            worker.finished.connect(self._on_annotated_pgn_worker_finished)
            register_worker(worker)
            worker.start()
        except Exception as e:
            logger.error("Failed to start annotated PGN export: %s", e, exc_info=True)
            self.btn_export.setEnabled(True)
            self.btn_cancel_export.setVisible(False)
            if self._export_toast is not None:
                self._export_toast.update(tr("toast.export.failed", error=e), variant="error")
            else:
                ToastManager.error(self, tr("toast.export.failed", error=e))
            self._export_toast = None

    def _on_annotated_pgn_export_progress(self, processed: int, total: int) -> None:
        if self._export_toast is not None:
            self._export_toast.update(
                tr("toast.export.pgn_progress", processed=processed, total=total),
                variant="loading",
            )
            self._export_toast.set_progress(processed / total if total else 0)

    def _on_annotated_pgn_exported(self, count: int, skipped: int) -> None:
        if self._export_toast is not None:
            if count:
                message = tr("toast.export.pgn_done")
                if skipped:
                    message += " " + trn("toast.export.skipped_suffix", skipped)
                self._export_toast.update(message, variant="success")
            elif skipped:
                self._export_toast.update(
                    trn("toast.export.none_skipped", skipped),
                    variant="warning",
                )
            else:
                self._export_toast.update(tr("toast.export.no_games"), variant="warning")
            self._export_toast = None

    def _on_annotated_pgn_export_cancelled(self, _count: int, _skipped: int) -> None:
        if self._export_toast is not None:
            self._export_toast.update(
                tr("toast.export.cancelled"), variant="warning"
            )
            self._export_toast = None

    def _on_annotated_pgn_export_error(self, message: str) -> None:
        if self._export_toast is not None:
            self._export_toast.update(
                tr("toast.export.failed", error=message), variant="error"
            )
            self._export_toast = None

    def _on_annotated_pgn_worker_finished(self) -> None:
        self._export_worker = None
        self.btn_export.setEnabled(True)
        self.btn_cancel_export.setVisible(False)
        self.btn_cancel_export.setEnabled(True)
        self.btn_cancel_export.setText(tr("history.header.cancel_export_btn"))

    def _cancel_annotated_pgn_export(self) -> None:
        if self._export_worker is None:
            return
        self._export_worker.request_cancel()
        self.btn_cancel_export.setEnabled(False)
        self.btn_cancel_export.setText(tr("history.header.cancelling_export_btn"))

    def import_games(self):
        handle: ToastHandle | None = None
        try:
            from PyQt6.QtWidgets import QFileDialog

            file_name, _ = QFileDialog.getOpenFileName(
                self, tr("dialog.history.import_csv_title"), "", tr("dialog.history.export_csv_filter")
            )
            if not file_name:
                return

            handle = ToastManager.loading(self, tr("toast.import.loading"))

            worker = CsvImportWorker(self.history_manager, file_name)
            self._import_worker = worker

            def _on_import_finished(imported_count: int, skipped_count: int):
                logger.info(
                    f"Imported {imported_count} games from {file_name} (skipped: {skipped_count})"
                )
                self.apply_filters()
                if imported_count > 0:
                    self.games_imported.emit(imported_count)
                handle.update(
                    tr("toast.import.csv_done", imported=imported_count, skipped=skipped_count),
                    variant="success",
                )
                self._import_worker = None

            def _on_import_error(err: str):
                logger.error(f"Import failed: {err}")
                handle.update(tr("toast.import.failed", error=err), variant="error")
                self._import_worker = None

            worker.imported.connect(_on_import_finished)
            worker.error.connect(_on_import_error)
            worker.finished.connect(lambda w=worker: remove_worker(w))
            register_worker(worker)
            worker.start()

        except Exception as e:
            logger.error(f"Failed to start import: {e}")
            if handle is not None:
                handle.dismiss()
            ToastManager.error(self, tr("toast.import.start_failed", error=e))

    def refresh_styles(self, *, include_rows: bool = True):
        """Refresh data-driven children; view chrome is owned by global QSS."""
        if hasattr(self, "filter_bar"):
            self.filter_bar.refresh_styles()
        if hasattr(self, "batch_selection_bar"):
            self.batch_selection_bar.refresh_styles()
        if hasattr(self, "batch_queue_card"):
            self.batch_queue_card.refresh_styles()
        if hasattr(self, "batch_collapsed_bar"):
            self.batch_collapsed_bar.refresh_styles()
        if hasattr(self, "export_csv_action"):
            self._refresh_export_menu_icons()
        if include_rows and hasattr(self, "game_list"):
            self.game_list.refresh_styles()
        if hasattr(self, "import_view"):
            self.import_view.refresh_styles()
