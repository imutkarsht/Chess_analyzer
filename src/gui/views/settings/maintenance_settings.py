"""Cache clearing and database maintenance actions."""

import os

from PyQt6.QtWidgets import QVBoxLayout

from src.backend.storage.cache import AnalysisCache
from src.backend.storage.game_history import GameHistoryManager
from src.gui.components import Button, ButtonVariant, confirm_dialog
from src.gui.views.settings.components import SettingsForm
from src.gui.views.settings.storage_actions import close_analyzer_cache, ensure_idle
from src.gui.views.settings.storage_card import StorageCard
from src.i18n import tr, trn
from src.utils.logger import logger
from src.utils.path_utils import get_resource_path, get_user_data_dir


def rebuild_opening_index() -> str:
    """Delete and regenerate the derived opening index from bundled data."""
    from src.backend.analysis.opening_db import OpeningDB

    db_path = os.path.join(get_user_data_dir(), "openings.db")
    for suffix in ("", "-wal", "-shm"):
        try:
            os.remove(db_path + suffix)
        except FileNotFoundError:
            continue

    opening_db = OpeningDB(db_path)
    try:
        opening_db.connect()
        opening_db.initialize(get_resource_path("assets/openings"))
    finally:
        opening_db.close()
    return db_path


class MaintenanceSettings(StorageCard):
    """Reclaim space from the caches and the history database."""

    def __init__(self, parent=None):
        super().__init__(tr("settings.maintenance.title"), parent)
        self.setup_ui()

    def setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        outer.addWidget(self.form)

        self.clear_cache_btn = Button(
            tr("settings.maintenance.clear_cache_btn"),
            ButtonVariant.FILLED,
            icon="broom",
            tooltip=tr("settings.maintenance.clear_cache_tooltip"),
            on_click=self.clear_cache,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.clear_cache_row"),
            self.clear_cache_btn,
            hint=tr("settings.maintenance.clear_cache_hint"),
            width=None,
        )

        self.clear_explanations_btn = Button(
            tr("settings.maintenance.clear_explanations_btn"),
            ButtonVariant.FILLED,
            icon="comment-slash",
            tooltip=tr("settings.maintenance.clear_explanations_tooltip"),
            on_click=self.clear_explanations,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.clear_explanations_row"),
            self.clear_explanations_btn,
            hint=tr("settings.maintenance.clear_explanations_hint"),
            width=None,
        )

        self.clear_api_cache_btn = Button(
            tr("settings.maintenance.clear_api_btn"),
            ButtonVariant.FILLED,
            icon="cloud-download-alt",
            tooltip=tr("settings.maintenance.clear_api_tooltip"),
            on_click=self.clear_api_cache,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.clear_api_row"),
            self.clear_api_cache_btn,
            hint=tr("settings.maintenance.clear_api_hint"),
            width=None,
        )

        self.clear_explorer_cache_btn = Button(
            tr("settings.maintenance.clear_explorer_btn"),
            ButtonVariant.FILLED,
            icon="globe",
            tooltip=tr("settings.maintenance.clear_explorer_tooltip"),
            on_click=self.clear_explorer_cache,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.clear_explorer_row"),
            self.clear_explorer_cache_btn,
            hint=tr("settings.maintenance.clear_explorer_hint"),
            width=None,
        )

        self.optimize_db_btn = Button(
            tr("settings.maintenance.optimize_db_btn"),
            ButtonVariant.FILLED,
            icon="tools",
            tooltip=tr("settings.maintenance.optimize_db_tooltip"),
            on_click=self.optimize_db,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.optimize_db_row"),
            self.optimize_db_btn,
            hint=tr("settings.maintenance.optimize_db_hint"),
            width=None,
        )

        self.rebuild_index_btn = Button(
            tr("settings.maintenance.rebuild_index_btn"),
            ButtonVariant.FILLED,
            icon="sync-alt",
            tooltip=tr("settings.maintenance.rebuild_index_tooltip"),
            on_click=self.rebuild_index,
            parent=self,
        )
        self.form.add_row(
            tr("settings.maintenance.rebuild_index_row"),
            self.rebuild_index_btn,
            hint=tr("settings.maintenance.rebuild_index_hint"),
            width=None,
            advanced=True,
        )

        for btn in (
            self.clear_cache_btn,
            self.clear_explanations_btn,
            self.clear_api_cache_btn,
            self.clear_explorer_cache_btn,
            self.optimize_db_btn,
            self.rebuild_index_btn,
        ):
            btn.setMaximumWidth(200)
        self.register_busy_widgets(
            self.clear_cache_btn,
            self.clear_explanations_btn,
            self.clear_api_cache_btn,
            self.clear_explorer_cache_btn,
            self.optimize_db_btn,
            self.rebuild_index_btn,
        )

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def clear_cache(self) -> None:
        if not ensure_idle(self.window()):
            return
        if not confirm_dialog(
            self,
            tr("settings.maintenance.clear_cache_confirm_title"),
            tr("settings.maintenance.clear_cache_confirm_body"),
            confirm_label=tr("settings.maintenance.clear_cache_btn"),
        ):
            return
        close_analyzer_cache(self.window())
        self.run_task(
            lambda: AnalysisCache().clear_cache(),
            self._on_analysis_cleared,
            loading_message=tr("settings.maintenance.clear_cache_loading"),
        )

    def _on_analysis_cleared(self, removed) -> None:
        n = int(removed)
        self._toast(trn("settings.maintenance.clear_cache_toast", n, count=f"{n:,}"))
        self.data_changed.emit()

    def clear_explanations(self) -> None:
        if not confirm_dialog(
            self,
            tr("settings.maintenance.clear_explanations_confirm_title"),
            tr("settings.maintenance.clear_explanations_confirm_body"),
            confirm_label=tr("settings.maintenance.clear_explanations_btn"),
        ):
            return
        close_analyzer_cache(self.window())
        self.run_task(
            lambda: AnalysisCache().clear_explanations(),
            self._on_explanations_cleared,
            loading_message=tr("settings.maintenance.clear_explanations_loading"),
        )

    def _on_explanations_cleared(self, removed) -> None:
        n = int(removed)
        self._toast(
            trn("settings.maintenance.clear_explanations_toast", n, count=f"{n:,}")
        )
        self.data_changed.emit()

    def clear_api_cache(self) -> None:
        if not confirm_dialog(
            self,
            tr("settings.maintenance.clear_api_confirm_title"),
            tr("settings.maintenance.clear_api_confirm_body"),
            confirm_label=tr("settings.maintenance.clear_api_btn"),
        ):
            return
        self.run_task(
            lambda: GameHistoryManager().clear_api_cache(),
            self._on_api_cleared,
            loading_message=tr("settings.maintenance.clear_api_loading"),
        )

    def _on_api_cleared(self, _result) -> None:
        self._toast(tr("settings.maintenance.clear_api_toast"))
        self.data_changed.emit()

    def clear_explorer_cache(self) -> None:
        if not confirm_dialog(
            self,
            tr("settings.maintenance.clear_explorer_confirm_title"),
            tr("settings.maintenance.clear_explorer_confirm_body"),
            confirm_label=tr("settings.maintenance.clear_explorer_btn"),
        ):
            return
        self.run_task(
            lambda: GameHistoryManager().clear_explorer_cache(),
            self._on_explorer_cleared,
            loading_message=tr("settings.maintenance.clear_explorer_loading"),
        )

    def _on_explorer_cleared(self, removed) -> None:
        n = int(removed)
        self._toast(
            trn("settings.maintenance.clear_explorer_toast", n, count=f"{n:,}")
        )
        self.data_changed.emit()

    def optimize_db(self) -> None:
        if not ensure_idle(self.window()):
            return
        close_analyzer_cache(self.window())
        self.run_task(
            self._optimize_database,
            self._on_optimized,
            loading_message=tr("settings.maintenance.optimize_db_loading"),
        )

    @staticmethod
    def _optimize_database() -> None:
        history = GameHistoryManager()
        history.vacuum()
        history.checkpoint()

    def _on_optimized(self, _result) -> None:
        self._toast(tr("settings.maintenance.optimize_db_toast"))
        self.data_changed.emit()

    def rebuild_index(self) -> None:
        if not confirm_dialog(
            self,
            tr("settings.maintenance.rebuild_index_confirm_title"),
            tr("settings.maintenance.rebuild_index_confirm_body"),
            confirm_label=tr("settings.maintenance.rebuild_index_confirm_btn"),
        ):
            return
        explorer = getattr(self.window(), "explorer_view", None)
        explorer_db = getattr(explorer, "opening_db", None)
        if explorer_db is not None:
            explorer_db.close()
        self.run_task(
            rebuild_opening_index,
            lambda _result: self._on_index_rebuilt(explorer_db),
            lambda message: self._on_index_failed(explorer_db, message),
            loading_message=tr("settings.maintenance.rebuild_index_loading"),
        )

    def _on_index_rebuilt(self, explorer_db) -> None:
        if explorer_db is not None:
            explorer_db.connect()
        self._toast(tr("settings.maintenance.rebuild_index_toast"))
        self.data_changed.emit()

    def _on_index_failed(self, explorer_db, message) -> None:
        # Restore the explorer's handle even when the rebuild failed.
        if explorer_db is not None:
            try:
                explorer_db.connect()
            except Exception as e:  # pragma: no cover - defensive
                logger.error(f"Could not reopen opening index: {e}")
        self._report_error(message)

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def set_advanced_visible(self, visible: bool) -> None:
        self.setVisible(True)
        self.form.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        for btn in (
            self.clear_cache_btn,
            self.clear_explanations_btn,
            self.clear_api_cache_btn,
            self.clear_explorer_cache_btn,
            self.optimize_db_btn,
            self.rebuild_index_btn,
        ):
            btn.refresh_styles()
