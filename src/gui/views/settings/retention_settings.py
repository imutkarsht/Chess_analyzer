"""Cache retention policy: TTLs and the analysis-cache capacity."""

from PyQt6.QtWidgets import QVBoxLayout

from src.backend.storage.cache import AnalysisCache
from src.gui.components import SliderCounter
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.gui.views.settings.storage_card import StorageCard
from src.i18n import tr, trn


def _explorer_ttl_choices() -> list[tuple[int | None, str]]:
    return [
        (1, tr("settings.retention.ttl.1h")),
        (6, tr("settings.retention.ttl.6h")),
        (24, tr("settings.retention.ttl.24h")),
        (48, tr("settings.retention.ttl.48h")),
        (168, tr("settings.retention.ttl.7d")),
        (720, tr("settings.retention.ttl.30d")),
        (None, tr("settings.retention.ttl.never")),
    ]


def _explanation_ttl_choices() -> list[tuple[int | None, str]]:
    return [
        (7, tr("settings.retention.ttl.7d")),
        (30, tr("settings.retention.ttl.30d")),
        (90, tr("settings.retention.ttl.90d")),
        (365, tr("settings.retention.ttl.1y")),
        (None, tr("settings.retention.ttl.never")),
    ]


class RetentionSettings(StorageCard):
    """How long caches are kept and how many evaluations are stored."""

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.retention.title"), parent)
        self.config_manager = config_manager
        self.setup_ui()

    def setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        outer.addWidget(self.form)

        self.explorer_ttl_combo = self.binder.add(
            "explorer_cache_ttl_hours",
            make_select(180),
            choices=_explorer_ttl_choices(),
            width=180,
        )

        self.analysis_cap_input = SliderCounter(
            10_000,
            1_000_000,
            step=10_000,
            format_value=lambda val: f"{int(val):,}",
            parent=self,
        )
        # The grouped value ("250,000") needs more room than the default label.
        self.analysis_cap_input.value_label.setFixedWidth(64)
        self.analysis_cap_input.setMaximumWidth(280)
        self.binder.add(
            "analysis_cache_max_entries",
            self.analysis_cap_input,
            hint=tr("settings.retention.cap_hint"),
            width=None,
            on_change=self._apply_capacity,
        )

        self.explain_ttl_combo = self.binder.add(
            "explain_cache_ttl_days",
            make_select(180),
            choices=_explanation_ttl_choices(),
            width=180,
        )

        self.register_busy_widgets(self.analysis_cap_input)

    def _apply_capacity(self, value) -> None:
        """Apply a lower cap immediately instead of waiting for the next run."""
        try:
            cap = int(value)
        except (TypeError, ValueError):
            return
        self.run_task(
            lambda: AnalysisCache().prune_cache(cap),
            self._on_pruned,
            loading_message=tr("settings.retention.pruning_loading"),
        )

    def _on_pruned(self, removed) -> None:
        if removed:
            n = int(removed)
            self._toast(trn("settings.retention.pruned_toast", n, count=f"{n:,}"))
        self.data_changed.emit()

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self) -> None:
        self.binder.load()

    def set_advanced_visible(self, visible: bool) -> None:
        # Every row is advanced, so the whole card disappears in Basic mode.
        self.setVisible(visible)
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.analysis_cap_input.refresh_styles()
