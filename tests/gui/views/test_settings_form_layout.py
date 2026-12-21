# SPDX-License-Identifier: GPL-3.0-only
"""SettingsForm labels wrap, scale with zoom, and stack on narrow panels."""

from __future__ import annotations

from PyQt6.QtWidgets import QFormLayout, QVBoxLayout, QWidget

from src.gui.components import Input, Label, SliderCounter
from src.gui.theme import ThemeManager
from src.gui.views.settings.components import LABEL_WIDTH, SettingsForm

LONG_LABEL = "Expliquer également les coups Meilleur, Excellent, Bon et de la théorie"
LONG_HINT = (
    "Une explication très longue qui doit se replier sur plusieurs lignes "
    "dans la colonne d'aide disponible."
)


def _shown_form(qtbot, qapp, width: int):
    window = QWidget()
    root = QVBoxLayout(window)
    form = SettingsForm()
    root.addWidget(form)
    root.addStretch(1)
    control = Input()
    form.add_row(LONG_LABEL, control, hint=LONG_HINT)
    qtbot.addWidget(window)
    window.resize(width, 500)
    window.show()
    qapp.processEvents()
    qapp.processEvents()
    return window, form, control


def _row_label(form: SettingsForm, control: Input) -> Label:
    label = form.form.labelForField(control.parentWidget())
    assert isinstance(label, Label)
    return label


def test_settings_labels_wrap_and_follow_zoom(qtbot, qapp):
    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.0)
        _window, form, control = _shown_form(qtbot, qapp, 1200)
        label = _row_label(form, control)

        assert label.wordWrap()
        assert form.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.DontWrapRows
        assert label.width() == LABEL_WIDTH
        assert label.height() >= label.heightForWidth(label.width())

        ThemeManager.set_text_scale(1.55)
        qapp.processEvents()

        assert form.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.DontWrapRows
        assert label.width() == ThemeManager.scaled_px(LABEL_WIDTH)
        assert label.height() >= label.heightForWidth(label.width())
    finally:
        ThemeManager.set_text_scale(previous_scale)


def test_settings_form_stacks_when_narrow_and_restores_columns(qtbot, qapp):
    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.0)
        window, form, control = _shown_form(qtbot, qapp, 380)
        label = _row_label(form, control)

        assert form.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.WrapAllRows
        assert label.width() <= form.width()
        assert label.height() >= label.heightForWidth(label.width())

        window.resize(900, 500)
        qapp.processEvents()
        qapp.processEvents()

        assert form.form.rowWrapPolicy() == QFormLayout.RowWrapPolicy.DontWrapRows
        assert label.width() == LABEL_WIDTH
        assert label.height() >= label.heightForWidth(label.width())
    finally:
        ThemeManager.set_text_scale(previous_scale)


def test_slider_row_hint_stays_below_scaled_controls(qtbot, qapp):
    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.0)
        window = QWidget()
        root = QVBoxLayout(window)
        form = SettingsForm()
        root.addWidget(form)
        root.addStretch(1)
        counter = SliderCounter(
            0,
            100,
            step=5,
            value=79,
            format_value=lambda val: f"{int(val)}%",
        )
        counter.setMaximumWidth(240)
        form.add_row(
            "Intensité de la texture",
            counter,
            hint="S'applique aux textures Bois, Roche, Acier et Marbre (0–100 %).",
            width=None,
        )
        qtbot.addWidget(window)
        window.resize(900, 400)
        window.show()
        qapp.processEvents()

        # Live zoom is the strict case: the row must re-measure immediately.
        ThemeManager.set_text_scale(1.55)
        qapp.processEvents()
        qapp.processEvents()

        wrapper = counter.parentWidget()
        hint = next(
            child
            for child in wrapper.findChildren(Label)
            if child.text().startswith("S'applique")
        )
        assert (
            hint.geometry().top() - counter.geometry().bottom()
            >= ThemeManager.scaled_px(10, minimum=1)
        )
        for button in (counter.minus_btn, counter.plus_btn):
            assert button.width() == ThemeManager.scaled_px(28, minimum=1)
            assert button.geometry().bottom() < counter.height()
        assert (
            counter.value_label.width()
            >= counter.value_label.fontMetrics().horizontalAdvance("79%")
        )
    finally:
        ThemeManager.set_text_scale(previous_scale)
