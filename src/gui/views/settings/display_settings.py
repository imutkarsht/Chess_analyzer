# SPDX-License-Identifier: GPL-3.0-only
"""Display, typography, interface language, and notification settings."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QGroupBox, QVBoxLayout

from src.gui.components import ToastManager
from src.gui.theme import ThemeManager
from src.gui.views.settings.components import SettingsBinder, SettingsForm, make_select
from src.i18n import available_languages, tr


class DisplaySettings(QGroupBox):
    """Text scale, UI font family, interface language, and toast placement."""

    theme_refreshed = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.display.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(10)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        outer.addWidget(self.form)

        self.text_scale_combo = self.binder.add(
            "ui_text_scale",
            width=None,
            on_change=self._on_text_scale_changed,
        )
        self.font_family_combo = self.binder.add(
            "ui_font_family",
            make_select(),
            choices=self._font_family_choices(),
            hint="",
            width=None,
            on_change=self._on_font_family_changed,
        )
        self.app_language_combo = self.binder.add(
            "app_language",
            choices=self._language_choices(),
            label=tr("settings.app_language.row_label"),
            hint="",
            width=None,
            on_change=self._on_language_changed,
        )
        self.toast_position_combo = self.binder.add(
            "toast_position",
            hint="",
            width=None,
            on_change=self._on_toast_position_changed,
        )

        ThemeManager.instance().theme_changed.connect(
            self._on_runtime_theme_changed
        )

    @staticmethod
    def _font_family_choices() -> list[tuple[object, str]]:
        return [
            ("", tr("settings.ui_font_family.choice.default")),
            *((family, family) for family in ThemeManager.available_ui_font_families()),
        ]

    @staticmethod
    def _language_choices() -> list[tuple[object, str]]:
        """Installed languages plus System; native names are never translated."""
        choices: list[tuple[object, str]] = [
            ("system", tr("settings.app_language.choice.system"))
        ]
        choices.extend((code, native) for code, native in available_languages())
        return choices

    def _on_text_scale_changed(self, scale_pct) -> None:
        pct = str(scale_pct)
        self.config_manager.set("ui_text_scale", pct)
        ThemeManager.set_text_scale(int(pct) / 100.0)
        self.theme_refreshed.emit()

    def _on_font_family_changed(self, family) -> None:
        value = str(family or "")
        self.config_manager.set("ui_font_family", value)
        ThemeManager.set_font_family(value)
        self.theme_refreshed.emit()

    def _on_language_changed(self, _language) -> None:
        ToastManager.info(self, tr("settings.app_language.restart_toast"))

    def _on_toast_position_changed(self, position) -> None:
        ToastManager.configure(position=position)

    def _on_runtime_theme_changed(self, *_args) -> None:
        try:
            self._sync_text_scale_selection()
        except RuntimeError:
            pass

    def _sync_text_scale_selection(self) -> None:
        if not hasattr(self, "text_scale_combo"):
            return
        active_pct = str(round(ThemeManager.text_scale() * 100))
        if self.text_scale_combo.find_value(active_pct) >= 0:
            self.binder._set_widget("ui_text_scale", active_pct)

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


__all__ = ["DisplaySettings"]
