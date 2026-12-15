"""Keyboard shortcut preset settings."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.constants import SHORTCUT_PRESET_LABELS
from src.gui.components import Button, ButtonVariant, Label, TextRole, TextTone
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.i18n import tr

_PRESET_DISPLAY = {
    "standard": lambda: tr("settings.shortcuts.preset.standard"),
    "vim": lambda: tr("settings.shortcuts.preset.vim"),
}


class ShortcutSettings(QGroupBox):
    """Lets the user pick a shortcut preset and view all shortcuts."""

    preset_changed = pyqtSignal(str)

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.shortcuts.title"), parent)
        self.config_manager = config_manager
        self._bindings: list[dict] = []
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)

        self.desc_label = Label(
            tr("settings.shortcuts.description"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        layout.addWidget(self.desc_label)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        self.preset_combo = make_select(300)
        for preset_id, label in SHORTCUT_PRESET_LABELS.items():
            label_fn = _PRESET_DISPLAY.get(preset_id)
            self.preset_combo.addItem(
                label_fn() if label_fn is not None else label,
                preset_id,
            )
        self.binder.add(
            "shortcut_preset",
            self.preset_combo,
            on_change=lambda _value: self.preset_changed.emit(self.current_preset()),
        )
        layout.addWidget(self.form)

        self.help_btn = Button(
            tr("settings.shortcuts.view_all_btn"),
            ButtonVariant.FILLED,
            icon="keyboard",
            tooltip=tr("settings.shortcuts.view_all_tooltip"),
            on_click=self._open_help,
            parent=self,
        )
        self.help_btn.setMaximumWidth(200)
        layout.addWidget(self.help_btn)
        layout.addStretch(1)

        self.refresh_styles()

    def current_preset(self) -> str:
        return self.preset_combo.currentData()

    def set_bindings(self, bindings: list[dict]):
        self._bindings = bindings

    def reload_from_config(self):
        self.binder.load()

    def set_advanced_visible(self, visible):
        # Shortcuts are useful to every user.
        pass

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.help_btn.refresh_styles()

    def _open_help(self):
        window = self.window()
        if hasattr(window, "show_shortcuts_help"):
            window.show_shortcuts_help()
