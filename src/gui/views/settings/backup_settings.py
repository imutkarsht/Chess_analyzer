"""Manual database backup and restore."""

import time

from PyQt6.QtWidgets import QFileDialog, QVBoxLayout

from src.backend.storage.backup import (
    BackupError,
    BackupSummary,
    create_backup,
    default_backup_path,
    inspect_backup,
    restore_backup,
)
from src.gui.components import Button, ButtonVariant, confirm_dialog
from src.gui.views.settings.components import SettingsForm
from src.gui.views.settings.storage_actions import (
    close_analyzer_cache,
    ensure_idle,
    refresh_after_data_change,
)
from src.gui.views.settings.storage_card import StorageCard
from src.i18n import tr, trn
from src.utils.format_utils import format_bytes


class BackupSettings(StorageCard):
    """Write a consistent snapshot of the local database, or restore one."""

    def __init__(self, parent=None):
        super().__init__(tr("settings.backup.title"), parent)
        self.setup_ui()

    def setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        outer.addWidget(self.form)

        self.backup_btn = Button(
            tr("settings.backup.backup_btn"),
            ButtonVariant.FILLED,
            icon="save",
            tooltip=tr("settings.backup.backup_tooltip"),
            on_click=self.backup_now,
            parent=self,
        )
        self.form.add_row(
            tr("settings.backup.backup_row"),
            self.backup_btn,
            hint=tr("settings.backup.backup_hint"),
            width=None,
        )

        self.restore_btn = Button(
            tr("settings.backup.restore_btn"),
            ButtonVariant.DANGER,
            icon="upload",
            tooltip=tr("settings.backup.restore_tooltip"),
            on_click=self.restore_from_backup,
            parent=self,
        )
        self.form.add_row(
            tr("settings.backup.restore_row"),
            self.restore_btn,
            hint=tr("settings.backup.restore_hint"),
            width=None,
        )

        for btn in (self.backup_btn, self.restore_btn):
            btn.setMaximumWidth(220)
        self.register_busy_widgets(self.backup_btn, self.restore_btn)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def backup_now(self) -> None:
        if not ensure_idle(self.window()):
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("settings.backup.save_dialog_title"),
            default_backup_path(),
            tr("settings.backup.save_dialog_filter"),
        )
        if not path:
            return
        self.run_task(
            lambda: create_backup(path),
            self._on_backup_done,
            loading_message=tr("settings.backup.saving_loading"),
        )

    def _on_backup_done(self, summary: BackupSummary) -> None:
        self._toast(
            trn(
                "settings.backup.saved_toast",
                summary.games,
                size=format_bytes(summary.size_bytes),
                count=f"{summary.games:,}",
            )
        )

    def restore_from_backup(self) -> None:
        if not ensure_idle(self.window()):
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("settings.backup.open_dialog_title"),
            "",
            tr("settings.backup.open_dialog_filter"),
        )
        if not path:
            return

        # Validation is read-only and fast enough to keep inline, so the
        # confirmation dialog can show exactly what will be restored.
        try:
            summary = inspect_backup(path)
        except BackupError as e:
            self._report_error(str(e))
            return

        created = time.strftime("%Y-%m-%d %H:%M", time.localtime(summary.created_at))
        message = tr(
            "settings.backup.restore_confirm_body",
            games=f"{summary.games:,}",
            analyses=f"{summary.analyses:,}",
            explanations=f"{summary.explanations:,}",
            created=created,
        )
        if not confirm_dialog(
            self,
            tr("settings.backup.restore_confirm_title"),
            message,
            confirm_label=tr("settings.backup.restore_confirm_btn"),
        ):
            return

        close_analyzer_cache(self.window())
        self.run_task(
            lambda: restore_backup(path),
            self._on_restored,
            loading_message=tr("settings.backup.restoring_loading"),
        )

    def _on_restored(self, summary: BackupSummary) -> None:
        refresh_after_data_change(self.window())
        self.data_changed.emit()
        self._toast(
            trn(
                "settings.backup.restored_toast",
                summary.games,
                count=f"{summary.games:,}",
            )
        )

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def set_advanced_visible(self, visible: bool) -> None:
        self.setVisible(True)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.backup_btn.refresh_styles()
        self.restore_btn.refresh_styles()
