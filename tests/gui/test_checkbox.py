# SPDX-License-Identifier: GPL-3.0-only
"""Shared checkbox variants, including the animated settings switch."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QFocusEvent

from src.gui.components import Checkbox, CheckboxVariant
from src.gui.views.settings.components import SettingsBinder, SettingsForm


class _FakeConfig:
    def get(self, key, default=None):
        if key == "use_cache":
            return True
        return default

    def set(self, key, value):
        return None


def test_switch_variant_publishes_its_property(qtbot):
    switch = Checkbox("", CheckboxVariant.SWITCH)
    qtbot.addWidget(switch)

    assert switch.variant is CheckboxVariant.SWITCH
    assert switch.property("checkboxVariant") == "switch"


def test_hidden_switch_snaps_to_target_without_animation(qtbot):
    switch = Checkbox("", CheckboxVariant.SWITCH)
    qtbot.addWidget(switch)

    switch.setChecked(True)

    assert switch.isChecked() is True
    assert switch.switchPosition == 1.0


def test_visible_switch_animates_between_states(qtbot):
    switch = Checkbox("", CheckboxVariant.SWITCH)
    qtbot.addWidget(switch)
    switch.show()

    switch.setChecked(True)
    qtbot.waitUntil(lambda: switch.switchPosition == 1.0, timeout=500)

    switch.setChecked(False)
    qtbot.waitUntil(lambda: switch.switchPosition == 0.0, timeout=500)

    assert switch.isChecked() is False


def test_switch_click_toggles_and_text_extends_the_size_hint(qtbot):
    plain = Checkbox("", CheckboxVariant.SWITCH)
    labelled = Checkbox("Accent tint", CheckboxVariant.SWITCH)
    qtbot.addWidget(plain)
    qtbot.addWidget(labelled)
    plain.show()

    qtbot.mouseClick(plain, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: plain.switchPosition == 1.0, timeout=500)

    assert plain.isChecked() is True
    assert plain._keyboard_focus is False
    assert labelled.sizeHint().width() > plain.sizeHint().width()


def test_switch_focus_ring_is_keyboard_only(qtbot):
    switch = Checkbox("", CheckboxVariant.SWITCH)
    qtbot.addWidget(switch)

    switch.focusInEvent(
        QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.TabFocusReason)
    )
    assert switch._keyboard_focus is True

    switch.focusInEvent(
        QFocusEvent(QEvent.Type.FocusIn, Qt.FocusReason.MouseFocusReason)
    )
    assert switch._keyboard_focus is False


def test_bool_settings_bind_to_a_switch(qapp):
    form = SettingsForm()
    binder = SettingsBinder(_FakeConfig(), form)

    checkbox = binder.add("use_cache")

    assert isinstance(checkbox, Checkbox)
    assert checkbox.variant is CheckboxVariant.SWITCH
    assert checkbox.isChecked() is True
    assert checkbox.switchPosition == 1.0
    assert checkbox.accessibleName() == "Reuse cached evaluations"
    form.deleteLater()
