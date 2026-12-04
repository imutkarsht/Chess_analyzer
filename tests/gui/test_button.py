"""Central Button component: variants, sizes, loading and selection."""

import pytest
from PyQt6.QtGui import QIcon

from src.gui.components import Button, ButtonSize, ButtonVariant


def _button(qtbot, text="", **kwargs):
    button = Button(text, **kwargs)
    qtbot.addWidget(button)
    return button


def test_danger_text_is_readable_on_the_active_surface(qapp):
    """Soft destructive buttons use a text tint that passes small-text contrast."""
    from src.gui.styles import Styles

    assert Styles.contrast_ratio(Styles.COLOR_DANGER_TEXT, Styles.COLOR_SURFACE) >= 4.5


def test_solid_danger_button_keeps_white_ink_under_bright_accent(qapp):
    """Solid danger primary buttons stay readable even when ON_ACCENT is black."""
    from src.gui.styles import Styles
    from src.gui.theme import ThemeManager

    previous_accent = ThemeManager.accent()
    try:
        ThemeManager.set_accent("#FF9500")
        assert Styles.COLOR_ON_ACCENT == "#000000"
        assert Styles.contrast_ratio(Styles.COLOR_ON_DANGER, Styles.COLOR_DANGER_FILL) >= 4.5
        btn = Button("Delete", ButtonVariant.PRIMARY, danger=True)
        assert btn._icon_color() == Styles.COLOR_ON_DANGER
    finally:
        ThemeManager.set_accent(previous_accent)


def test_click_runs_the_handler(qtbot):
    calls = []
    button = _button(qtbot, "Run", on_click=lambda: calls.append(True))

    button.click()

    assert calls == [True]


def test_loading_disables_input_and_restores_it(qtbot):
    calls = []
    button = _button(qtbot, "Save", on_click=lambda: calls.append(True))

    button.set_loading(True)

    assert button.is_loading()
    assert not button.isEnabled()
    button.click()
    assert calls == []

    button.set_loading(False)

    assert button.isEnabled()
    assert not button.is_loading()
    button.click()
    assert calls == [True]


def test_loading_keeps_a_previously_disabled_button_disabled(qtbot):
    button = _button(qtbot, "Save")
    button.setEnabled(False)

    button.set_loading(True)
    button.set_loading(False)

    assert not button.isEnabled()


def test_icon_only_button_is_square_and_hides_text(qtbot):
    button = _button(
        qtbot,
        "Delete",
        size=ButtonSize.SM,
        icon_position="only",
        icon="fa5s.trash",
        tooltip="Delete",
    )

    assert button.text() == ""
    assert button.width() == button.height() == 28
    assert button.toolTip() == "Delete"
    assert button.accessibleName() == "Delete"


def test_checkable_button_toggles(qtbot):
    button = _button(qtbot, "Toggle", checkable=True)

    assert not button.isChecked()

    button.click()

    assert button.isChecked()


def test_variant_and_size_changes_preserve_state(qtbot):
    button = _button(qtbot, "Load", checkable=True)
    button.setChecked(True)

    button.set_variant(ButtonVariant.OUTLINED)
    button.set_size(ButtonSize.LG)

    assert button.variant is ButtonVariant.OUTLINED
    assert button.size is ButtonSize.LG
    assert button.text() == "Load"
    assert button.isChecked()


def test_refresh_styles_reapplies_the_icon(qtbot):
    button = _button(qtbot, "Coach", variant=ButtonVariant.TONAL, icon="fa5s.magic")
    button.setIcon(QIcon())

    button.refresh_styles()

    assert not button.icon().isNull()


def test_accent_signal_refreshes_buttons_automatically(qtbot):
    from src.gui.theme import ThemeManager

    button = _button(qtbot, "Coach", variant=ButtonVariant.TONAL, icon="fa5s.magic")
    button.setIcon(QIcon())

    ThemeManager.instance().accent_changed.emit("#123456")

    assert not button.icon().isNull()
    with pytest.raises(ValueError):
        Button(variant="banana")
    with pytest.raises(ValueError):
        Button(icon_position="middle")


def test_font_and_text_colour_overrides(qtbot):
    button = Button(
        "October 2026",
        ButtonVariant.GHOST,
        font_size=17,
        font_weight=600,
        text_color="#123456",
    )
    qtbot.addWidget(button)

    sheet = button.styleSheet()
    assert "font-size: 17px" in sheet
    assert "font-weight: 600" in sheet
    assert "color: #123456" in sheet

    button.set_text_color("#abcdef")
    assert "color: #abcdef" in button.styleSheet()
