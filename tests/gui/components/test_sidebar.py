"""Sidebar default-state and preference persistence."""

import pytest

from src.gui.components.layout.sidebar import COLLAPSED_WIDTH, EXPANDED_WIDTH, Sidebar
from tests.support.fakes import make_config


@pytest.mark.parametrize(
    ("collapsed", "expected_width", "has_labels"),
    [(False, EXPANDED_WIDTH, True), (True, COLLAPSED_WIDTH, False)],
)
def test_sidebar_starts_in_configured_state(qapp, collapsed, expected_width, has_labels):
    sidebar = Sidebar(make_config(sidebar_start_collapsed=collapsed))

    assert sidebar._collapsed is collapsed
    assert sidebar.width() == expected_width
    assert sidebar._nav_buttons[0].text() == ("Analyze" if has_labels else "")
    sidebar.deleteLater()


def test_apply_preferences_reflects_new_setting(qapp):
    config = make_config(sidebar_start_collapsed=False)
    sidebar = Sidebar(config)

    config.set("sidebar_start_collapsed", True)
    sidebar.apply_preferences()
    assert sidebar._collapsed is True

    config.set("sidebar_start_collapsed", False)
    sidebar.apply_preferences()
    assert sidebar._collapsed is False
    sidebar.deleteLater()


@pytest.mark.parametrize("collapsed", [False, True])
def test_sidebar_scales_width_icons_and_buttons_with_text_zoom(qapp, qtbot, collapsed):
    from PyQt6.QtWidgets import QApplication

    from src.gui.theme import ThemeManager

    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.55)
        sidebar = Sidebar(make_config(sidebar_start_collapsed=collapsed))
        qtbot.addWidget(sidebar)
        sidebar.show()
        QApplication.processEvents()

        expected_width = ThemeManager.scaled_px(
            COLLAPSED_WIDTH if collapsed else EXPANDED_WIDTH, minimum=1
        )
        assert sidebar.width() == expected_width
        assert sidebar._nav_buttons[0].text() == ("" if collapsed else "Analyze")
        assert sidebar._nav_buttons[0].iconSize().height() == ThemeManager.scaled_px(
            22, minimum=1
        )
        assert sidebar.btn_collapse.text() == ""
        assert sidebar.btn_collapse.iconSize().height() == ThemeManager.scaled_px(
            16, minimum=1
        )
        for button in (*sidebar._nav_buttons, sidebar.btn_help, sidebar.btn_exit):
            assert button.geometry().right() < sidebar.width()
    finally:
        ThemeManager.set_text_scale(previous_scale)


def test_sidebar_rescales_live_on_text_zoom_change(qapp, qtbot):
    from PyQt6.QtWidgets import QApplication

    from src.gui.theme import ThemeManager

    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.0)
        sidebar = Sidebar(make_config(sidebar_start_collapsed=True))
        qtbot.addWidget(sidebar)
        sidebar.show()
        QApplication.processEvents()
        assert sidebar.width() == COLLAPSED_WIDTH

        ThemeManager.set_text_scale(1.55)
        QApplication.processEvents()
        assert sidebar.width() == ThemeManager.scaled_px(COLLAPSED_WIDTH, minimum=1)
        assert sidebar._nav_buttons[0].minimumWidth() == 0
        assert sidebar._nav_buttons[0].geometry().right() < sidebar.width()

        ThemeManager.set_text_scale(1.0)
        QApplication.processEvents()
        assert sidebar.width() == COLLAPSED_WIDTH
    finally:
        ThemeManager.set_text_scale(previous_scale)
