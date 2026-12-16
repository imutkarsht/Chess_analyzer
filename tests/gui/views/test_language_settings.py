# SPDX-License-Identifier: GPL-3.0-only
"""Display card: language selection, text scale, UI font, and toast position."""

from __future__ import annotations

import pytest

from tests.support.fakes import make_config


@pytest.fixture
def display_widget(qapp, monkeypatch):
    from src.gui.views.settings.display_settings import DisplaySettings

    infos: list[str] = []
    monkeypatch.setattr(
        "src.gui.views.settings.display_settings.ToastManager.info",
        lambda _parent, message: infos.append(message),
    )
    config = make_config()
    widget = DisplaySettings(config)
    yield widget, config, infos
    widget.deleteLater()


def test_language_selector_lists_system_and_installed_languages(display_widget):
    widget, _config, _infos = display_widget
    values = [
        widget.app_language_combo.itemData(index)
        for index in range(widget.app_language_combo.count())
    ]
    assert values[0] == "system"
    assert "en" in values


def test_language_selection_persists_and_shows_restart_hint(display_widget):
    widget, config, infos = display_widget

    widget.app_language_combo.set_current_value("en")

    assert config.config["app_language"] == "en"
    assert infos and "restart" in infos[-1].lower()
