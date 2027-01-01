"""Full-game analysis settings."""

from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.gui.components import SliderCounter
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.i18n import tr


def _time_cap_choices() -> list[tuple[float | None, str]]:
    """The engine also receives a depth limit, so 'No cap' means depth-only."""
    return [
        (0.5, tr("settings.time_per_move.choice.0_5")),
        (1.0, tr("settings.time_per_move.choice.1")),
        (2.0, tr("settings.time_per_move.choice.2")),
        (3.0, tr("settings.time_per_move.choice.3")),
        (5.0, tr("settings.time_per_move.choice.5")),
        (10.0, tr("settings.time_per_move.choice.10")),
        (None, tr("settings.time_per_move.choice.never")),
    ]


class FullAnalysisSettings(QGroupBox):
    """How the engine searches positions during a full-game analysis."""

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.full_analysis.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        layout.addWidget(self.form)

        self.depth_combo = self.binder.add(
            "analysis_depth",
            make_select(100),
            choices=[(depth, str(depth)) for depth in range(10, 26)],
            hint=tr("settings.full_analysis.depth_hint"),
            width=100,
        )

        self.time_cap_combo = self.binder.add(
            "time_per_move",
            make_select(150),
            choices=_time_cap_choices(),
            width=150,
        )

        self.multi_pv_input = SliderCounter(1, 5, step=1, parent=self)
        self.multi_pv_input.setMaximumWidth(220)
        self.binder.add(
            "multi_pv",
            self.multi_pv_input,
            hint=tr("settings.full_analysis.multi_pv_hint"),
            width=None,
        )

        self.cache_checkbox = self.binder.add("use_cache")
        self.play_auto_save_checkbox = self.binder.add("play_auto_save_games")
        self.play_include_stats_checkbox = self.binder.add("play_include_in_stats")

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self):
        self.binder.load()

    def set_advanced_visible(self, visible):
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.multi_pv_input.refresh_styles()
