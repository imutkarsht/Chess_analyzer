# SPDX-License-Identifier: GPL-3.0-only
"""Language card: installed languages, persistence, restart hint."""

from __future__ import annotations

import pytest

from tests.support.fakes import make_config


@pytest.fixture
def language_widget(qapp, monkeypatch):
    from src.gui.views.settings.language_settings import LanguageSettings

    infos: list[str] = []
    monkeypatch.setattr(
        "src.gui.views.settings.language_settings.ToastManager.info",
        lambda _parent, message: infos.append(message),
    )
    config = make_config()
    widget = LanguageSettings(config)
    yield widget, config, infos
    widget.deleteLater()


def test_language_selector_lists_system_and_installed_languages(language_widget):
    widget, _config, _infos = language_widget
    values = [
        widget.app_language_combo.itemData(index)
        for index in range(widget.app_language_combo.count())
    ]
    assert values[0] == "system"
    assert "en" in values


def test_language_selection_persists_and_shows_restart_hint(language_widget):
    widget, config, infos = language_widget

    widget.app_language_combo.set_current_value("en")

    assert config.config["app_language"] == "en"
    assert infos and "restart" in infos[-1].lower()
