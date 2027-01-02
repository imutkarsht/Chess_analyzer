# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn settings card (history sync, match defaults, drill options)."""

from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.gui.components import SliderCounter
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.i18n import tr


class PlaySettings(QGroupBox):
    """Preferences for Play vs Engine, Retry Mistakes, and Puzzles."""

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.play.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        layout.addWidget(self.form)

        # History & Stats
        self.play_auto_save_checkbox = self.binder.add("play_auto_save_games")
        self.play_include_stats_checkbox = self.binder.add("play_include_in_stats")

        # Match Defaults
        self.default_elo_input = SliderCounter(600, 3200, step=100, parent=self)
        self.default_elo_input.setMaximumWidth(220)
        self.binder.add(
            "play_default_elo",
            self.default_elo_input,
            width=None,
        )
        self.default_clock_combo = self.binder.add(
            "play_default_clock",
            make_select(150),
            width=150,
        )
        self.default_eval_bar_checkbox = self.binder.add("play_default_eval_bar")
        self.default_premoves_checkbox = self.binder.add("play_default_premoves")
        self.default_takebacks_checkbox = self.binder.add("play_default_takebacks")

        # Drills (Retry Mistakes & Puzzles)
        self.batch_size_combo = self.binder.add(
            "play_batch_size",
            make_select(120),
            width=120,
        )
        self.hide_solved_checkbox = self.binder.add("play_hide_solved_default")
        self.animate_intro_checkbox = self.binder.add("play_animate_intro")

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self) -> None:
        self.binder.load()

    def set_advanced_visible(self, visible: bool) -> None:
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.default_elo_input.refresh_styles()
