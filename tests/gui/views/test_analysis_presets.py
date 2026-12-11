# SPDX-License-Identifier: GPL-3.0-only
"""Analysis preset selection in Settings."""

from unittest.mock import patch

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest


@pytest.fixture
def isolated_config(tmp_path, monkeypatch):
    monkeypatch.setattr("src.utils.config.get_user_data_dir", lambda: str(tmp_path))
    return tmp_path / "config.json"


def _settings_view(qtbot, isolated_config):
    from src.gui.views.settings_view import SettingsView

    with patch(
        "src.utils.config.get_user_data_dir",
        return_value=str(isolated_config.parent),
    ):
        view = SettingsView()
    qtbot.addWidget(view)
    return view


def test_preset_cards_default_to_light(qtbot, isolated_config):
    view = _settings_view(qtbot, isolated_config)

    assert view.analysis_preset_settings.current_preset() == "light"
    assert view.config_manager.analysis_preset == "light"
    assert view.analysis_preset_settings._cards["light"].isChecked() is True
    assert view.analysis_preset_settings.status_label.isHidden() is True


def test_clicking_balanced_applies_all_managed_values(qtbot, isolated_config):
    view = _settings_view(qtbot, isolated_config)
    changes = []
    view.engine_settings_changed.connect(lambda: changes.append(True))

    view.analysis_preset_settings._cards["balanced"].click()

    assert view.config_manager.analysis_preset == "balanced"
    assert view.config_manager.analysis_depth == 18
    assert view.config_manager.time_per_move == 2.0
    assert view.config_manager.multi_pv == 3
    assert view.config_manager.live_analysis_time == 1.0
    assert view.config_manager.live_multi_pv == 3
    assert view.full_analysis_settings.multi_pv_input.text() == "3"
    assert view.analysis_preset_settings.current_preset() == "balanced"
    assert changes == [True]


def test_manual_change_switches_to_custom_and_preserves_value(qtbot, isolated_config):
    view = _settings_view(qtbot, isolated_config)
    view.analysis_preset_settings._cards["balanced"].click()

    view.full_analysis_settings.multi_pv_input.setValue(5)
    view.full_analysis_settings.multi_pv_input.editingFinished.emit()

    assert view.config_manager.analysis_preset == "custom"
    assert view.config_manager.multi_pv == 5
    assert view.analysis_preset_settings.current_preset() == "custom"
    assert view.analysis_preset_settings.custom_badge.isHidden() is False
    assert (
        view.analysis_preset_settings.status_label.text()
        == "Manual changes are preserved."
    )


def test_clicking_preset_after_custom_resets_values(qtbot, isolated_config):
    view = _settings_view(qtbot, isolated_config)
    view.analysis_preset_settings._cards["deep"].click()
    view.full_analysis_settings.multi_pv_input.setValue(5)
    view.full_analysis_settings.multi_pv_input.editingFinished.emit()
    assert view.analysis_preset_settings.current_preset() == "custom"

    view.analysis_preset_settings._cards["light"].click()

    assert view.config_manager.analysis_preset == "light"
    assert view.config_manager.analysis_depth == 16
    assert view.config_manager.multi_pv == 2
    assert view.analysis_preset_settings.current_preset() == "light"


def test_preset_cards_support_arrow_key_radio_navigation(qtbot):
    from src.gui.views.settings.analysis_preset_settings import AnalysisPresetSettings

    widget = AnalysisPresetSettings()
    qtbot.addWidget(widget)
    widget.show()
    selected = []
    widget.preset_selected.connect(selected.append)

    light = widget._cards["light"]
    light.setFocus()
    QTest.keyClick(light, Qt.Key.Key_Right)

    assert widget._cards["balanced"].isChecked() is True
    assert selected == ["balanced"]
    assert widget._cards["balanced"].check.isVisible() is True
    assert widget._cards["light"].check.isVisible() is False

    widget.set_preset("custom")
    assert widget.current_preset() == "custom"
    assert widget.custom_badge.isVisible() is True
    assert all(not card.isChecked() for card in widget._cards.values())
