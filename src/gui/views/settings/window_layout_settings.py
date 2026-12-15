"""Window and sidebar layout settings."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.gui.components import RadioChoice, TooltipManager
from src.gui.theme import Motion
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.i18n import tr


class WindowLayoutSettings(QGroupBox):
    """Sidebar behaviour and window geometry persistence."""

    sidebar_prefs_changed = pyqtSignal()
    history_view_changed = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.window_layout.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        outer.addWidget(self.form)

        self._add_sidebar_row()
        self.history_view_combo = self.binder.add(
            "history_view_mode",
            make_select(180),
            width=180,
            on_change=lambda _value: self.history_view_changed.emit(),
        )
        self.remember_window_checkbox = self.binder.add("remember_window_geometry")
        self.tooltips_checkbox = self.binder.add(
            "tooltips_enabled",
            on_change=TooltipManager.set_enabled,
        )
        self.motion_combo = self.binder.add(
            "motion_mode",
            make_select(180),
            width=180,
            on_change=Motion.set_mode,
        )

    def _add_sidebar_row(self):
        self.sidebar_choice = RadioChoice(
            [
                (False, tr("settings.window_layout.sidebar_expanded")),
                (True, tr("settings.window_layout.sidebar_collapsed")),
            ]
        )
        self.sidebar_expanded_radio, self.sidebar_collapsed_radio = (
            self.sidebar_choice.radios()
        )
        self.binder.add(
            "sidebar_start_collapsed",
            self.sidebar_choice,
            label=tr("settings.window_layout.sidebar_label"),
            hint="",
            width=None,
            on_change=lambda _value: self.sidebar_prefs_changed.emit(),
        )

    def sync_sidebar_pref(self):
        """Re-read the saved sidebar preference into the radio group."""
        self.sidebar_choice.setValue(
            self.config_manager.sidebar_start_collapsed
        )

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self):
        self.binder.load()
        Motion.set_mode(self.config_manager.motion_mode)

    def set_advanced_visible(self, visible):
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.sidebar_choice.refresh_styles()
