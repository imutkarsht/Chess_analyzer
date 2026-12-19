# SPDX-License-Identifier: GPL-3.0-only
"""Wheel input normalisation and eased scrolling behaviour."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtWidgets import QScrollArea, QWidget

from src.gui.theme import Motion
from src.gui.utils.smooth_scroll import SmoothScroll


@pytest.fixture(autouse=True)
def _restore_motion():
    previous_enabled = Motion._enabled
    previous_mode = Motion.mode()
    previous_speed = Motion.speed()
    yield
    Motion.set_enabled(previous_enabled)
    Motion.set_mode(previous_mode)
    Motion.set_speed(previous_speed)


def _scroll_area(qtbot) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(False)
    content = QWidget()
    content.setFixedSize(4000, 4000)
    area.setWidget(content)
    area.resize(300, 300)
    area.show()
    qtbot.addWidget(area)
    qtbot.waitUntil(lambda: area.verticalScrollBar().maximum() > 0, timeout=1000)
    return area


def _wheel_event(
    *,
    angle_y: int = 0,
    angle_x: int = 0,
    pixel_y: int = 0,
    pixel_x: int = 0,
    shift: bool = False,
    phase: Qt.ScrollPhase = Qt.ScrollPhase.NoScrollPhase,
) -> QWheelEvent:
    modifiers = (
        Qt.KeyboardModifier.ShiftModifier
        if shift
        else Qt.KeyboardModifier.NoModifier
    )
    return QWheelEvent(
        QPointF(10, 10),
        QPointF(10, 10),
        QPoint(pixel_x, pixel_y),
        QPoint(angle_x, angle_y),
        Qt.MouseButton.NoButton,
        modifiers,
        phase,
        False,
    )


def test_pixel_delta_streams_directly_and_hands_off_at_edges(qtbot):
    area = _scroll_area(qtbot)
    scroller = SmoothScroll(area, step=48)
    bar = area.verticalScrollBar()
    bar.setValue(200)

    assert scroller.handle(_wheel_event(pixel_y=25)) is True
    assert bar.value() == 175

    bar.setValue(bar.minimum())
    event = _wheel_event(pixel_y=25)
    assert scroller.handle(event) is False
    assert bar.value() == bar.minimum()
    assert event.isAccepted() is False

    bar.setValue(bar.maximum())
    event = _wheel_event(pixel_y=-25)
    assert scroller.handle(event) is False
    assert bar.value() == bar.maximum()


def test_angle_delta_scrolls_proportionally_without_motion(qtbot):
    Motion.set_enabled(False)
    area = _scroll_area(qtbot)
    scroller = SmoothScroll(area, step=48)
    bar = area.verticalScrollBar()
    horizontal = area.horizontalScrollBar()
    bar.setValue(500)
    horizontal.setValue(200)

    # One notch is one step; fine deltas keep their subpixel remainder.
    assert scroller.handle(_wheel_event(angle_y=120)) is True
    assert bar.value() == 452
    for _ in range(5):
        assert scroller.handle(_wheel_event(angle_y=20)) is True
    assert bar.value() == 412
    for _ in range(3):
        assert scroller.handle(_wheel_event(angle_y=1)) is True
    assert bar.value() == 411

    # Shift routes the same wheel input to the horizontal bar.
    assert scroller.handle(_wheel_event(angle_y=120, shift=True)) is True
    assert horizontal.value() == 152
    assert bar.value() == 411


def test_rapid_notches_retarget_one_follower(qtbot):
    Motion.set_enabled(True)
    area = _scroll_area(qtbot)
    scroller = SmoothScroll(area, step=48)
    bar = area.verticalScrollBar()
    bar.setValue(1000)
    seen: list[int] = []
    bar.valueChanged.connect(seen.append)

    assert scroller.handle(_wheel_event(angle_y=120)) is True
    qtbot.waitUntil(lambda: bar.value() < 1000, timeout=1000)
    follower = scroller._followers[id(bar)]
    for _ in range(2):
        assert scroller.handle(_wheel_event(angle_y=120)) is True

    assert len(scroller._followers) == 1
    assert scroller._followers[id(bar)] is follower
    assert follower.target == 856
    qtbot.waitUntil(lambda: bar.value() == 856, timeout=1500)
    assert len(seen) >= 2
    assert all(
        later <= earlier
        for earlier, later in zip(seen, seen[1:], strict=False)
    )
    assert not follower.active


def test_fine_input_cancels_tween_and_phase_begin_clears_remainder(qtbot):
    Motion.set_enabled(True)
    area = _scroll_area(qtbot)
    scroller = SmoothScroll(area, step=48)
    bar = area.verticalScrollBar()
    bar.setValue(1000)

    assert scroller.handle(_wheel_event(angle_y=120)) is True
    follower = scroller._followers[id(bar)]
    assert follower.active
    # A precision-touchpad event takes over directly without snapping ahead.
    assert scroller.handle(_wheel_event(angle_y=25)) is True
    assert not follower.active
    assert bar.value() == 990

    Motion.set_enabled(False)
    bar.setValue(500)
    scroller.handle(_wheel_event(angle_y=1))
    assert scroller.handle(
        _wheel_event(phase=Qt.ScrollPhase.ScrollBegin)
    ) is False
    scroller.handle(_wheel_event(angle_y=1))
    assert bar.value() == 500
