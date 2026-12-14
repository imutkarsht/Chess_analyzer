# SPDX-License-Identifier: GPL-3.0-only
"""Interface-language settings: one catalog-driven selector."""

from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.gui.components import Label, TextRole, TextTone, ToastManager
from src.gui.views.settings.components import SettingsBinder, SettingsForm
from src.i18n import available_languages, tr


class LanguageSettings(QGroupBox):
    """Language selector for installed catalog packs."""

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.app_language.label"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(10)

        self.desc_label = Label(
            tr("settings.app_language.description"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        layout.addWidget(self.desc_label)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        self.app_language_combo = self.binder.add(
            "app_language",
            choices=self._language_choices(),
            label=tr("settings.app_language.row_label"),
            hint="",
            width=None,
            on_change=self._on_language_changed,
        )
        layout.addWidget(self.form)

    def _language_choices(self) -> list[tuple[object, str]]:
        """Installed languages plus System; native names are never translated."""
        choices: list[tuple[object, str]] = [
            ("system", tr("settings.app_language.choice.system"))
        ]
        choices.extend((code, native) for code, native in available_languages())
        return choices

    def _on_language_changed(self, _language) -> None:
        ToastManager.info(self, tr("settings.app_language.restart_toast"))

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self):
        self.binder.load()

    def set_advanced_visible(self, visible):
        # Language is useful to every user.
        pass

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()


__all__ = ["LanguageSettings"]
