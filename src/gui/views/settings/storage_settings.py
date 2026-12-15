"""Read-only storage usage and access to the local data folder."""


from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from src.backend.storage.stats import StorageStats, collect_storage_stats
from src.gui.components import Button, ButtonVariant, Label, TextRole
from src.gui.styles import Styles
from src.gui.utils.links import open_path
from src.gui.views.settings.components import SettingsForm
from src.gui.views.settings.storage_card import StorageCard
from src.i18n import tr, trn
from src.utils.format_utils import format_bytes, format_count
from src.utils.path_utils import get_user_data_dir

_STAT_ROWS = (
    ("database", lambda: tr("settings.storage.row.database")),
    ("games", lambda: tr("settings.storage.row.games")),
    ("analyses", lambda: tr("settings.storage.row.analyses")),
    ("explanations", lambda: tr("settings.storage.row.explanations")),
    ("api_cache", lambda: tr("settings.storage.row.api_cache")),
    ("explorer_cache", lambda: tr("settings.storage.row.explorer_cache")),
    ("openings", lambda: tr("settings.storage.row.openings")),
)


class StorageSettings(StorageCard):
    """Shows what is stored locally and opens the data folder."""

    def __init__(self, parent=None):
        super().__init__(tr("settings.storage.title"), parent)
        self.stat_labels: dict[str, Label] = {}
        self.setup_ui()

    def setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        outer.addWidget(self.form)

        for key, label_fn in _STAT_ROWS:
            value = Label("—", role=TextRole.BODY)
            self.stat_labels[key] = value
            self.form.add_row(label_fn(), value, hint="", width=None)

        self.refresh_btn = Button(
            tr("settings.storage.refresh_btn"),
            ButtonVariant.FILLED,
            icon="sync-alt",
            tooltip=tr("settings.storage.refresh_tooltip"),
            on_click=self.refresh_stats,
            parent=self,
        )
        self.open_folder_btn = Button(
            tr("settings.storage.open_folder_btn"),
            ButtonVariant.FILLED,
            icon="folder-open",
            tooltip=tr("settings.storage.open_folder_tooltip"),
            on_click=self.open_data_folder,
            parent=self,
        )
        for btn in (self.refresh_btn, self.open_folder_btn):
            btn.setMaximumWidth(180)

        folder_row = QWidget()
        Styles.apply_transparent(folder_row)
        row = QHBoxLayout(folder_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(self.refresh_btn)
        row.addWidget(self.open_folder_btn)
        row.addStretch(1)
        self.form.add_row(
            tr("settings.storage.folder_label"),
            folder_row,
            hint=tr("settings.storage.folder_hint"),
            width=None,
        )

        self.register_busy_widgets(self.refresh_btn)

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def refresh_stats(self) -> None:
        """Re-read sizes and row counts without blocking the UI."""
        self.run_task(collect_storage_stats, self.apply_stats)

    def apply_stats(self, stats: StorageStats) -> None:
        self.stat_labels["database"].setText(
            format_bytes(stats.db_bytes + stats.wal_bytes)
        )
        self.stat_labels["games"].setText(format_count(stats.games))
        self.stat_labels["analyses"].setText(format_count(stats.analyses))
        self.stat_labels["explanations"].setText(format_count(stats.explanations))
        self.stat_labels["api_cache"].setText(
            trn(
                "settings.storage.api_cache_count",
                stats.api_cached_games,
                count=format_count(stats.api_cached_games),
            )
        )
        self.stat_labels["explorer_cache"].setText(
            trn(
                "settings.storage.explorer_cache_count",
                stats.explorer_positions,
                count=format_count(stats.explorer_positions),
            )
        )
        self.stat_labels["openings"].setText(format_bytes(stats.openings_bytes))

    def open_data_folder(self) -> None:
        folder = get_user_data_dir()
        open_path(folder)

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def set_advanced_visible(self, visible: bool) -> None:
        # Storage usage matters in both modes.
        self.setVisible(True)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.refresh_btn.refresh_styles()
        self.open_folder_btn.refresh_styles()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_stats()
