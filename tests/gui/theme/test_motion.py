# SPDX-License-Identifier: GPL-3.0-only
"""Central motion policy, presets, and animation helpers."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtWidgets import QScrollBar, QWidget

from src.gui.theme import (
    Motion,
    MotionDuration,
    MotionInterval,
    MotionPresets,
)


@pytest.fixture(autouse=True)
def restore_motion():
    previous_enabled = Motion._enabled
    previous_mode = Motion.mode()
    previous_speed = Motion.speed()
    yield
    Motion.set_enabled(previous_enabled)
    Motion.set_mode(previous_mode)
    Motion.set_speed(previous_speed)


def test_motion_is_disabled_in_tests_and_can_be_forced(qapp):
    Motion.set_enabled(None)
    assert Motion.should_animate() is False
    assert Motion.enabled() is False

    Motion.set_enabled(True)
    assert Motion.should_animate() is True

    Motion.set_enabled(False)
    assert Motion.should_animate() is False


def test_speed_scales_durations_and_intervals():
    Motion.set_speed(2.0)

    assert Motion.scaled_duration(MotionDuration.BASE) == 95
    assert Motion.interval(MotionInterval.SPINNER) == 35

    Motion.set_speed(0.5)

    assert Motion.scaled_duration(MotionDuration.BASE) == 380


def test_scroll_duration_is_bounded_and_speed_aware():
    Motion.set_speed(1.0)

    assert Motion.scroll_duration(0) == 90
    assert Motion.scroll_duration(400) == 220
    response = Motion.scroll_response()
    assert response == 0.06

    Motion.set_speed(2.0)

    assert Motion.scroll_duration(0) == 90
    assert Motion.scroll_response() == 0.03


def test_scroll_follower_retargets_to_cumulative_target(qtbot):
    Motion.set_enabled(True)
    bar = QScrollBar(Qt.Orientation.Vertical)
    bar.setRange(0, 1000)
    bar.setValue(500)
    qtbot.addWidget(bar)

    follower = Motion.scroll_follower(bar)
    follower.retarget(560)
    follower.retarget(640)

    assert follower.active
    assert follower.target == 640
    qtbot.waitUntil(lambda: bar.value() == 640, timeout=1500)
    assert not follower.active


def test_animate_snaps_when_motion_is_disabled(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.setMinimumWidth(100)
    Motion.set_enabled(False)

    animation = Motion.animate(widget, b"minimumWidth", 50, duration=100)

    assert animation is None
    assert widget.minimumWidth() == 50


def test_animate_runs_when_motion_is_forced(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    widget.setMinimumWidth(100)
    Motion.set_enabled(True)

    animation = Motion.animate(
        widget,
        b"minimumWidth",
        50,
        preset=MotionPresets.STATE,
    )

    assert animation is not None
    qtbot.waitUntil(lambda: widget.minimumWidth() == 50, timeout=500)


def test_parallel_and_sequence_groups_own_their_animations(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    Motion.set_enabled(True)

    geometry = Motion.animate(
        widget,
        b"geometry",
        QRect(0, 0, 10, 10),
        autostart=False,
    )
    opacity = Motion.animate(
        widget,
        b"minimumWidth",
        10,
        autostart=False,
    )
    parallel = Motion.parallel(widget, geometry, opacity)

    geometry_two = Motion.animate(
        widget,
        b"geometry",
        QRect(0, 0, 20, 20),
        autostart=False,
        replace=False,
    )
    opacity_two = Motion.animate(
        widget,
        b"minimumWidth",
        20,
        autostart=False,
        replace=False,
    )
    sequence = Motion.sequence(widget, geometry_two, opacity_two)

    assert parallel.animationCount() == 2
    assert sequence.animationCount() == 2
    parallel.deleteLater()
    sequence.deleteLater()


def test_value_animation_finishes_and_reports(qtbot):
    widget = QWidget()
    qtbot.addWidget(widget)
    Motion.set_enabled(True)
    values: list[float] = []
    finished: list[bool] = []

    animation = Motion.animate_value(
        widget,
        0.0,
        1.0,
        values.append,
        preset=MotionPresets.STATE,
        on_finished=lambda: finished.append(True),
    )

    assert animation is not None
    qtbot.waitUntil(lambda: finished == [True], timeout=1000)
    assert values[-1] == 1.0
    Motion.stop_animation(animation)
