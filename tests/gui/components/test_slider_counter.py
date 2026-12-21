# SPDX-License-Identifier: GPL-3.0-only
"""SliderCounter: stepped values, formatting, and animation policy."""

from __future__ import annotations

import pytest

from src.gui.components import SliderCounter
from src.gui.theme import Motion


def test_increment_and_decrement_clamp_to_bounds(qtbot):
    counter = SliderCounter(1, 3, value=2)
    qtbot.addWidget(counter)
    finished: list[bool] = []
    counter.editingFinished.connect(lambda: finished.append(True))

    counter.increment()
    assert counter.text() == "3"
    counter.increment()
    assert counter.text() == "3"
    counter.decrement()
    counter.decrement()
    assert counter.text() == "1"
    assert len(finished) == 4


def test_step_starts_from_a_dragged_value(qtbot):
    counter = SliderCounter(1, 10, value=2)
    qtbot.addWidget(counter)

    counter.slider.setValue(7)
    counter.increment()
    assert counter.text() == "8"
    counter.decrement()
    assert counter.text() == "7"


@pytest.mark.parametrize(
    ("start", "direction", "expected"),
    [(1.5, 1, "1.6"), (1.5, -1, "1.4"), (10.0, 1, "10.0")],
)
def test_float_steps_snap_to_the_step_grid(qtbot, start, direction, expected):
    counter = SliderCounter(0.5, 10.0, step=0.1, is_float=True, value=start)
    qtbot.addWidget(counter)

    if direction > 0:
        counter.increment()
    else:
        counter.decrement()

    assert counter.text() == expected


def test_step_controls_scale_with_text_and_fit_the_value(qtbot):
    from src.gui.theme import ThemeManager

    previous_scale = ThemeManager.text_scale()
    try:
        ThemeManager.set_text_scale(1.55)
        counter = SliderCounter(
            0,
            100,
            step=5,
            value=79,
            format_value=lambda val: f"{int(val)}%",
        )
        qtbot.addWidget(counter)
        counter.ensurePolished()

        side = ThemeManager.scaled_px(28, minimum=1)
        assert counter.minus_btn.width() == side
        assert counter.plus_btn.width() == side
        assert counter.value_label.minimumWidth() == ThemeManager.scaled_px(44, minimum=1)
        assert (
            counter.value_label.minimumWidth()
            >= counter.value_label.fontMetrics().horizontalAdvance("79%")
        )
    finally:
        ThemeManager.set_text_scale(previous_scale)


def test_formatted_values_use_the_custom_formatter(qtbot):
    counter = SliderCounter(
        10_000,
        1_000_000,
        step=10_000,
        value=250_000,
        format_value=lambda value: f"{int(value):,}",
    )
    qtbot.addWidget(counter)

    counter.increment()

    assert counter.text() == "260000"
    assert counter.value_label.text() == "260,000"


def test_increment_animates_when_motion_is_enabled(qtbot, monkeypatch):
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    counter = SliderCounter(1, 10, value=2)
    qtbot.addWidget(counter)
    finished: list[bool] = []
    counter.editingFinished.connect(lambda: finished.append(True))

    counter.increment()
    counter.increment()

    assert counter._value_animation is not None
    assert counter.text() == "4"
    qtbot.waitUntil(lambda: counter.value() == 4, timeout=1000)
    qtbot.waitUntil(lambda: finished == [True], timeout=1000)


def test_pressing_the_slider_stops_a_running_tween(qtbot, monkeypatch):
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    counter = SliderCounter(1, 10, value=2)
    qtbot.addWidget(counter)

    counter.increment()
    counter.slider.sliderPressed.emit()

    assert counter._value_animation is None
