"""Appearance cards: board display, layout, theme, and sound controls."""

import pytest
from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QColorDialog

from src.gui.components import CheckboxVariant, TooltipManager
from src.gui.views.settings.board_pieces_settings import BoardPiecesSettings
from src.gui.views.settings.display_settings import DisplaySettings
from src.gui.views.settings.sound_settings import SoundSettings
from src.gui.views.settings.theme_accent_settings import ThemeAccentSettings
from src.gui.views.settings.window_layout_settings import WindowLayoutSettings
from tests.support.fakes import make_config


class _TopLevelShowWatcher(QObject):
    def __init__(self):
        super().__init__()
        self.shown: list[object] = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Show and obj.isWindow():
            self.shown.append(obj)
        return False


def test_board_settings_never_shows_a_stray_top_level_window(qapp):
    """Gallery swatches must be parented before show so macOS stays full screen."""
    watcher = _TopLevelShowWatcher()
    qapp.installEventFilter(watcher)
    try:
        widget = BoardPiecesSettings(make_config())
        qapp.processEvents()
    finally:
        qapp.removeEventFilter(watcher)
    assert watcher.shown == []
    widget.deleteLater()


def test_board_display_toggles_reflect_saved_config(qapp):
    config = make_config(
        {"board_show_coordinates": False, "board_show_classification": False}
    )

    widget = BoardPiecesSettings(config)

    assert widget.coordinates_checkbox.isChecked() is False
    assert widget.classification_checkbox.isChecked() is False
    assert widget.coordinates_checkbox.variant is CheckboxVariant.SWITCH
    assert widget.classification_checkbox.variant is CheckboxVariant.SWITCH
    widget.deleteLater()


def test_settings_booleans_use_switch_variant(qapp):
    board = BoardPiecesSettings(make_config())
    layout = WindowLayoutSettings(make_config())
    sound = SoundSettings(make_config())
    theme = ThemeAccentSettings(make_config())

    switches = (
        board.coordinates_checkbox,
        layout.remember_window_checkbox,
        layout.tooltips_checkbox,
        sound.sound_checkbox,
        theme.tint_checkbox,
    )

    assert all(
        switch.variant is CheckboxVariant.SWITCH for switch in switches
    )
    assert layout.motion_combo.currentData() == "system"
    for widget in (board, layout, sound, theme):
        widget.deleteLater()


def test_motion_mode_selection_updates_the_global_policy(qapp, monkeypatch):
    from src.gui.theme import Motion

    applied = []
    monkeypatch.setattr(Motion, "set_mode", lambda mode: applied.append(mode))
    widget = WindowLayoutSettings(make_config())

    widget.motion_combo.set_current_value("off")

    assert applied == ["off"]
    widget.deleteLater()


def test_board_display_toggles_write_config_and_request_repaint(qapp):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    widget.coordinates_checkbox.setChecked(False)
    widget.classification_checkbox.setChecked(False)

    assert config.config["board_show_coordinates"] is False
    assert config.config["board_show_classification"] is False
    assert len(repaints) == 2
    widget.deleteLater()


@pytest.mark.parametrize(
    ("attribute", "key"),
    [
        ("best_move_arrow_checkbox", "board_show_best_move_arrow"),
        ("last_move_checkbox", "board_show_last_move"),
        ("eval_bar_checkbox", "board_show_eval_bar"),
    ],
)
def test_board_annotation_toggles_persist_and_repaint(qapp, attribute, key):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    checkbox = getattr(widget, attribute)
    assert checkbox.isChecked() is True

    checkbox.setChecked(False)

    assert config.config[key] is False
    assert repaints == [True]
    widget.deleteLater()


def test_wheel_navigation_toggle_persists_and_repaints(qapp):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    assert widget.wheel_navigation_checkbox.isChecked() is True
    widget.wheel_navigation_checkbox.setChecked(False)

    assert config.config["board_wheel_navigation"] is False
    assert repaints == [True]
    widget.deleteLater()


def test_board_advanced_rows_hide_in_basic_mode(qapp):
    widget = BoardPiecesSettings(make_config())

    widget.set_advanced_visible(False)

    assert widget.best_move_arrow_checkbox.parentWidget().isHidden() is True
    assert widget.last_move_checkbox.parentWidget().isHidden() is True
    assert widget.eval_bar_checkbox.parentWidget().isHidden() is True
    assert widget.coordinates_checkbox.parentWidget().isHidden() is False
    widget.deleteLater()


def test_sidebar_mode_radio_reflects_saved_config(qapp):
    widget = WindowLayoutSettings(make_config({"sidebar_start_collapsed": True}))

    assert widget.sidebar_collapsed_radio.isChecked() is True
    assert widget.sidebar_expanded_radio.isChecked() is False
    widget.deleteLater()


def test_sidebar_mode_radio_writes_config_and_notifies(qapp):
    config = make_config()
    widget = WindowLayoutSettings(config)
    changes = []
    widget.sidebar_prefs_changed.connect(lambda: changes.append(True))

    widget.sidebar_collapsed_radio.click()

    assert config.config["sidebar_start_collapsed"] is True
    assert changes == [True]

    widget.sidebar_expanded_radio.click()

    assert config.config["sidebar_start_collapsed"] is False
    assert len(changes) == 2
    widget.deleteLater()


def test_history_view_mode_persists_and_notifies(qapp):
    config = make_config({"history_view_mode": "compact"})
    widget = WindowLayoutSettings(config)
    changes = []
    widget.history_view_changed.connect(lambda: changes.append(True))

    assert widget.history_view_combo.currentData() == "compact"
    widget.history_view_combo.setCurrentIndex(
        widget.history_view_combo.findData("detailed")
    )

    assert config.config["history_view_mode"] == "detailed"
    assert changes == [True]
    widget.deleteLater()


def test_remember_window_geometry_toggle_persists(qapp):
    config = make_config()
    widget = WindowLayoutSettings(config)

    assert widget.remember_window_checkbox.isChecked() is True

    widget.remember_window_checkbox.setChecked(False)

    assert config.config["remember_window_geometry"] is False
    widget.deleteLater()


def test_tooltips_toggle_persists_and_updates_the_manager(qapp):
    manager = TooltipManager.instance(qapp)
    manager.set_enabled(True)
    config = make_config()
    widget = WindowLayoutSettings(config)

    assert widget.tooltips_checkbox.isChecked() is True

    widget.tooltips_checkbox.setChecked(False)

    assert config.config["tooltips_enabled"] is False
    assert manager.enabled is False

    widget.deleteLater()
    manager.set_enabled(True)
    manager.shutdown()


def test_board_gallery_keeps_its_four_column_layout(qapp):
    """Board swatches stay in the original compact 4-column grid."""
    widget = BoardPiecesSettings(make_config())
    widget.resize(1440, 700)
    widget.show()
    qapp.processEvents()
    widget._relayout_gallery(force=True)

    assert widget._gallery_signature is not None
    assert widget._gallery_signature[2] == 4
    assert widget.gallery_panel.width() == 280
    widget.hide()
    widget.deleteLater()


def test_piece_gallery_keeps_its_four_column_max(qapp, monkeypatch):
    """Many piece themes still wrap at four columns like the board gallery."""
    from PyQt6.QtGui import QPixmap

    from src.gui.board import piece_themes
    from src.gui.views.settings import board_pieces_settings

    monkeypatch.setattr(
        board_pieces_settings,
        "piece_theme_preview",
        lambda *_args, **_kwargs: QPixmap(96, 96),
    )
    monkeypatch.setattr(
        piece_themes,
        "get_piece_theme_names",
        lambda: [f"Theme {index}" for index in range(6)],
    )

    widget = BoardPiecesSettings(make_config())
    widget.tabs.set_current_index(1)
    widget.resize(1440, 700)
    widget.show()
    qapp.processEvents()
    widget._relayout_gallery(force=True)

    assert widget._gallery_signature is not None
    assert widget._gallery_signature[2] == 4
    widget.hide()
    widget.deleteLater()


def test_piece_gallery_with_many_themes_keeps_vertical_only_scroll(qapp, monkeypatch):
    """Overflowing piece galleries reserve scrollbar width and wrap to avoid horizontal scroll."""
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtWidgets import QScrollArea

    from src.gui.board import piece_themes
    from src.gui.views.settings import board_pieces_settings

    monkeypatch.setattr(
        board_pieces_settings,
        "piece_theme_preview",
        lambda *_args, **_kwargs: QPixmap(96, 96),
    )
    monkeypatch.setattr(
        piece_themes,
        "get_piece_theme_names",
        lambda: [f"Theme {index}" for index in range(16)],
    )

    area = QScrollArea()
    area.setWidgetResizable(True)
    widget = BoardPiecesSettings(make_config())
    area.setWidget(widget)

    widget.tabs.set_current_index(1)
    area.resize(1100, 700)
    area.show()
    qapp.processEvents()

    assert widget.gallery_scroll.horizontalScrollBar().maximum() == 0
    assert widget.gallery_scroll.viewport().width() >= widget.gallery_container.width()
    assert area.horizontalScrollBar().maximum() == 0
    assert widget.gallery_scroll.verticalScrollBar().maximum() > 0

    area.resize(760, 700)
    qapp.processEvents()
    assert widget._gallery_signature[2] <= 3
    assert area.horizontalScrollBar().maximum() == 0

    area.verticalScrollBar().setValue(80)
    widget.gallery_scroll.verticalScrollBar().setValue(120)
    qapp.processEvents()
    widget.piece_buttons["Theme 10"].click()
    qapp.processEvents()
    assert area.verticalScrollBar().value() == 80
    assert widget.gallery_scroll.verticalScrollBar().value() == 120

    area.hide()
    area.deleteLater()


def test_board_theme_change_persists_and_requests_repaint(qapp):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    widget.board_buttons["Blue"].click()

    assert config.config["board_theme"] == "Blue"
    assert repaints == [True]
    widget.deleteLater()


def test_piece_theme_change_persists_and_requests_repaint(qapp):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    assert "Standard" in widget.piece_buttons
    widget.piece_buttons["Standard"].click()

    assert config.config["piece_theme"] == "Standard"
    assert repaints == [True]
    widget.deleteLater()


def test_board_texture_change_persists_and_requests_repaint(qapp):
    config = make_config()
    widget = BoardPiecesSettings(config)
    repaints = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    assert "Wood" in widget.texture_cards
    widget.texture_cards["Wood"].click()

    assert config.config["board_texture"] == "Wood"
    assert widget.preview._board_texture == "Wood"
    assert repaints == [True]

    widget.texture_strength_input.setValue(80)
    widget.texture_strength_input.editingFinished.emit()
    assert config.config["board_texture_strength"] == 80
    assert widget.preview._board_texture_strength == 80
    assert len(repaints) == 2
    widget.deleteLater()


def test_theme_card_selection_persists_and_applies_theme(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    monkeypatch.setattr(ThemeManager, "set_theme_mode", lambda mode: applied.append(mode))
    config = make_config()
    widget = ThemeAccentSettings(config)

    widget.gallery.cards["dark"].click()

    assert config.config["theme_mode"] == "dark"
    assert applied == ["dark"]
    assert widget.gallery.cards["dark"].isChecked() is True
    widget.deleteLater()


def test_tint_row_is_visible_only_for_light_and_dark(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    monkeypatch.setattr(ThemeManager, "set_theme_mode", lambda mode: None)
    config = make_config({"theme_mode": "system"})
    widget = ThemeAccentSettings(config)
    assert widget.tint_row.isHidden() is True

    widget.gallery.cards["dark"].click()
    assert widget.tint_row.isHidden() is False

    widget.gallery.cards["dracula"].click()
    assert widget.tint_row.isHidden() is True
    widget.deleteLater()


def test_tint_checkbox_persists_and_applies(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    monkeypatch.setattr(ThemeManager, "set_tint_enabled", lambda enabled: applied.append(enabled))
    config = make_config({"theme_mode": "dark"})
    widget = ThemeAccentSettings(config)

    assert widget.tint_row.isHidden() is False
    widget.tint_checkbox.setChecked(True)

    assert config.config["tint_enabled"] is True
    assert applied == [True]
    widget.deleteLater()


def test_icon_style_persists_and_applies(qapp, monkeypatch):
    from src.gui.icons import IconStyleManager

    calls = []
    monkeypatch.setattr(
        IconStyleManager,
        "set_pack",
        classmethod(lambda cls, value: calls.append(value) or True),
    )
    config = make_config({"icon_style": "fontawesome"})
    widget = ThemeAccentSettings(config)

    widget.icon_style_combo.setCurrentIndex(
        widget.icon_style_combo.findData("phosphor")
    )

    assert config.config["icon_style"] == "phosphor"
    assert calls == ["phosphor"]
    widget.deleteLater()


def test_accent_preset_writes_config_and_applies(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: None)
    monkeypatch.setattr(ThemeManager, "set_accent", lambda color: applied.append(color))
    monkeypatch.setattr(ThemeManager, "mode", classmethod(lambda cls: "light"))
    config = make_config()
    widget = ThemeAccentSettings(config)

    widget.accent_buttons["Blue"].click()

    assert config.config["accent_color"] == "#3B82F6"
    assert config.config["accent_mode"] == "custom"
    assert applied == ["#3B82F6"]
    assert widget.accent_buttons["Blue"].isChecked() is True
    assert widget.custom_accent_btn.isChecked() is False
    widget.deleteLater()


def test_dark_mode_accent_presets_are_softer(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: None)
    monkeypatch.setattr(ThemeManager, "mode", classmethod(lambda cls: "dark"))
    widget = ThemeAccentSettings(make_config())

    assert widget.accent_buttons["Blue"].color == "#6F9BD8"
    assert widget.accent_buttons["Green"].color == "#5FB894"
    assert widget.accent_buttons["Orange"].color == "#D9A15E"

    monkeypatch.setattr(ThemeManager, "mode", classmethod(lambda cls: "light"))
    widget._refresh_accent_presets()

    assert widget.accent_buttons["Blue"].color == "#3B82F6"
    widget.deleteLater()


def test_preset_accent_remaps_when_theme_mode_changes(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    mode = {"value": "dark"}
    monkeypatch.setattr(ThemeManager, "mode", classmethod(lambda cls: mode["value"]))
    monkeypatch.setattr(
        ThemeManager,
        "active_bundle_owns_accent",
        classmethod(lambda cls: False),
    )
    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda _mode: None)
    monkeypatch.setattr(ThemeManager, "set_accent", lambda color: applied.append(color))
    config = make_config(
        {"theme_mode": "dark", "accent_mode": "custom", "accent_color": "#6F9BD8"}
    )
    widget = ThemeAccentSettings(config)
    assert widget.accent_buttons["Blue"].isChecked() is True

    mode["value"] = "light"
    widget._refresh_accent_presets()
    assert config.config["accent_color"] == "#3B82F6"
    assert applied == ["#3B82F6"]
    assert widget.accent_buttons["Blue"].isChecked() is True

    mode["value"] = "dark"
    widget._refresh_accent_presets()
    assert config.config["accent_color"] == "#6F9BD8"
    assert applied == ["#3B82F6", "#6F9BD8"]
    widget.deleteLater()


@pytest.mark.parametrize(
    ("accent_mode", "accent_color"),
    [("system", "#6F9BD8"), ("custom", "#123456")],
)
def test_non_preset_accents_do_not_remap_on_theme_change(
    qapp, monkeypatch, accent_mode, accent_color
):
    from src.gui.theme import ThemeManager

    applied = []
    mode = {"value": "dark"}
    monkeypatch.setattr(ThemeManager, "mode", classmethod(lambda cls: mode["value"]))
    monkeypatch.setattr(
        ThemeManager,
        "active_bundle_owns_accent",
        classmethod(lambda cls: False),
    )
    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda _mode: None)
    monkeypatch.setattr(ThemeManager, "set_accent", lambda color: applied.append(color))
    config = make_config(
        {
            "theme_mode": "dark",
            "accent_mode": accent_mode,
            "accent_color": accent_color,
        }
    )
    widget = ThemeAccentSettings(config)

    mode["value"] = "light"
    widget._refresh_accent_presets()

    assert config.config["accent_color"] == accent_color
    assert applied == []
    widget.deleteLater()


def test_system_accent_action_restores_system_mode(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: applied.append(mode))
    monkeypatch.setattr(ThemeManager, "set_accent", lambda color: None)
    config = make_config({"accent_mode": "custom", "accent_color": "#3B82F6"})
    widget = ThemeAccentSettings(config)

    widget.system_accent_btn.click()

    assert config.config["accent_mode"] == "system"
    assert applied == ["system"]
    assert widget.system_accent_btn.isChecked() is True
    assert all(not swatch.isChecked() for swatch in widget.accent_buttons.values())
    widget.deleteLater()


def test_custom_accent_dialog_persists_colour(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    applied = []
    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: None)
    monkeypatch.setattr(ThemeManager, "set_accent", lambda color: applied.append(color))
    monkeypatch.setattr(
        QColorDialog,
        "getColor",
        lambda *args, **kwargs: QColor("#123456"),
    )
    config = make_config()
    widget = ThemeAccentSettings(config)

    widget.custom_accent_btn.click()

    assert config.config["accent_color"] == "#123456"
    assert config.config["accent_mode"] == "custom"
    assert applied == ["#123456"]
    assert widget.custom_accent_btn.isChecked() is True
    widget.deleteLater()


def test_stored_custom_accent_selects_matching_preset(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: None)
    widget = ThemeAccentSettings(
        make_config({"accent_mode": "custom", "accent_color": "#3B82F6"})
    )

    assert widget.accent_buttons["Blue"].isChecked() is True
    assert widget.custom_accent_btn.isChecked() is False
    widget.deleteLater()


def test_stored_custom_accent_without_preset_marks_custom(qapp, monkeypatch):
    from src.gui.theme import ThemeManager

    monkeypatch.setattr(ThemeManager, "set_accent_mode", lambda mode: None)
    widget = ThemeAccentSettings(
        make_config({"accent_mode": "custom", "accent_color": "#123456"})
    )

    assert widget.custom_accent_btn.isChecked() is True
    assert all(not swatch.isChecked() for swatch in widget.accent_buttons.values())
    widget.deleteLater()


def test_sound_volume_defaults_and_persists(qapp):
    config = make_config()
    widget = SoundSettings(config)

    assert widget.volume_input.text() == "50"

    widget.volume_input.setValue(80)
    widget.volume_input.editingFinished.emit()

    assert config.config["sound_volume"] == 80
    widget.deleteLater()


def test_sound_volume_is_always_visible(qapp):
    """Volume is a core control now; only board annotation rows are advanced."""
    widget = SoundSettings(make_config())

    widget.set_advanced_visible(False)

    assert widget.volume_input.parentWidget().isHidden() is False
    assert widget.sound_checkbox.parentWidget().isHidden() is False
    widget.deleteLater()


def test_text_scale_and_font_family_controls_persist_and_sync(qapp, monkeypatch):
    """Text scale and UI font selectors persist, update ThemeManager live, and stay synced."""
    from src.gui.theme import ThemeManager

    applied_scales: list[float] = []
    applied_fonts: list[str] = []
    monkeypatch.setattr(
        ThemeManager, "set_text_scale", classmethod(lambda cls, s, apply=True: applied_scales.append(s))
    )
    monkeypatch.setattr(
        ThemeManager, "set_font_family", classmethod(lambda cls, f, apply=True: applied_fonts.append(f))
    )
    monkeypatch.setattr(
        ThemeManager,
        "available_ui_font_families",
        classmethod(lambda cls: ["Arial", "Helvetica"]),
    )

    config = make_config({"ui_text_scale": "100", "ui_font_family": ""})
    widget = DisplaySettings(config)
    repaints: list[bool] = []
    widget.theme_refreshed.connect(lambda: repaints.append(True))

    widget.text_scale_combo.set_current_value("125")
    widget.font_family_combo.set_current_value("Arial")

    assert config.config["ui_text_scale"] == "125"
    assert config.config["ui_font_family"] == "Arial"
    assert applied_scales == [1.25]
    assert applied_fonts == ["Arial"]
    assert len(repaints) == 2

    # Shortcut-driven runtime scale change updates the selector when ThemeManager updates.
    monkeypatch.setattr(ThemeManager, "text_scale", classmethod(lambda cls: 1.4))
    ThemeManager.instance().theme_changed.emit("dark")
    assert widget.text_scale_combo.currentData() == "140"
    widget.deleteLater()
