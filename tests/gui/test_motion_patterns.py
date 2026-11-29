# SPDX-License-Identifier: GPL-3.0-only
"""Reusable motion recipes: fade/slide and pulse behaviour."""

from __future__ import annotations

from PyQt6.QtCore import QRect
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QWidget

from src.gui.theme import Motion, MotionPresets
from src.gui.theme.motion import fade_slide, pulse

_START = QRect(0, 0, 40, 30)
_END = QRect(24, 18, 40, 30)


def test_fade_slide_applies_the_final_state_without_motion(qtbot):
    target = QWidget()
    qtbot.addWidget(target)
    effect = QGraphicsOpacityEffect(target)
    opacities: list[float] = []

    result = fade_slide(
        target,
        target,
        effect,
        b"geometry",
        start=_START,
        end=_END,
        preset=MotionPresets.TOAST_IN,
        opacity_start=0.0,
        opacity_end=0.8,
        on_opacity=opacities.append,
    )

    assert result is None
    assert target.geometry() == _END
    assert effect.opacity() == 0.8
    assert opacities == [0.8]


def test_fade_slide_runs_when_motion_is_enabled(qtbot, monkeypatch):
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    target = QWidget()
    qtbot.addWidget(target)
    effect = QGraphicsOpacityEffect(target)

    group = fade_slide(
        target,
        target,
        effect,
        b"geometry",
        start=_START,
        end=_END,
        preset=MotionPresets.TOAST_IN,
        opacity_start=0.0,
        opacity_end=1.0,
    )

    assert group is not None
    qtbot.waitUntil(lambda: target.geometry() == _END, timeout=1000)
    qtbot.waitUntil(lambda: effect.opacity() > 0.99, timeout=1000)


def test_pulse_honours_reduced_motion(qtbot):
    target = QWidget()
    qtbot.addWidget(target)
    effect = QGraphicsOpacityEffect(target)
    effect.setOpacity(0.2)

    result = pulse(effect, 0.2, 0.9)

    assert result is None
    assert effect.opacity() == 0.9


def test_pulse_creates_an_infinite_reversible_loop(qtbot, monkeypatch):
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    target = QWidget()
    qtbot.addWidget(target)
    effect = QGraphicsOpacityEffect(target)

    group = pulse(effect, 0.2, 0.9)

    assert group is not None
    assert group.loopCount() == -1
    qtbot.waitUntil(lambda: effect.opacity() > 0.25, timeout=1000)
    group.stop()
    group.deleteLater()
