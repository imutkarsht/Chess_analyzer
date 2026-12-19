# SPDX-License-Identifier: GPL-3.0-only
"""Core motion contract: durations, easings, presets and animation helpers.

Every animated surface in the GUI pulls its timing from this module, so the app
shares one motion language, one place to change, and one reduced-motion
contract. Reusable choreography built from these primitives lives in
:mod:`src.gui.theme.motion.motion_patterns`; widget-specific animation stays
with its widget.

This module owns:

* raw duration/easing/interval tokens
* semantic motion presets
* one-shot property/value tweens
* parallel/sequence groups
* smooth-scroll timing
* the single enabled/reduced-motion policy
* a code-level speed multiplier for global design changes
"""

from __future__ import annotations

import math
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from PyQt6 import sip
from PyQt6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QElapsedTimer,
    QObject,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QSequentialAnimationGroup,
    Qt,
    QVariantAnimation,
)
from PyQt6.QtGui import QGuiApplication
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QScrollBar


class MotionMode(StrEnum):
    """How much decorative motion the app should use."""

    SYSTEM = "system"
    FULL = "full"
    REDUCED = "reduced"
    OFF = "off"


class MotionDuration:
    """One-shot transition lengths, in milliseconds."""

    INSTANT = 90
    FAST = 140
    BASE = 190
    SLOW = 260

    # Looping indicators (skeletons, shimmer, pulses) are intentionally slow so
    # they read as ambient progress rather than as content movement.
    LOOP = 1200
    LOOP_SLOW = 2000
    PULSE = 900

    # Time constant for the retargetable wheel-scroll follower. A notch settles
    # over roughly 4x this value while remaining continuously retargetable.
    SCROLL_FOLLOW = 60


class MotionEasing:
    """Easing curves grouped by intent instead of by curve name."""

    ENTER = QEasingCurve.Type.OutCubic
    EXIT = QEasingCurve.Type.InCubic
    STATE = QEasingCurve.Type.InOutQuad
    LOOP = QEasingCurve.Type.InOutSine
    LINEAR = QEasingCurve.Type.Linear


class MotionDistance:
    """Spatial distances shared by slide/fade transitions, in pixels."""

    SLIDE_SMALL = 8
    SLIDE = 10
    OVERLAY = 10


class MotionInterval:
    """Frame/loop intervals for essential progress indicators, in ms."""

    FRAME = 16
    SPINNER = 70
    STATUS_SPINNER = 120
    PULSE = 30
    SHIMMER = 50
    AUTOSCROLL = 16


@dataclass(frozen=True)
class MotionPreset:
    """One semantic transition: duration, easing, and optional travel."""

    duration: int
    easing: QEasingCurve.Type
    distance: float = 0.0
    opacity_from: float = 1.0
    opacity_to: float = 1.0


class MotionPresets:
    """Named transitions used by the app's animated surfaces."""

    STATE = MotionPreset(MotionDuration.FAST, MotionEasing.STATE)
    LIST_SETTLE = MotionPreset(MotionDuration.BASE, MotionEasing.ENTER)
    SWITCH = MotionPreset(160, MotionEasing.STATE)
    DISCLOSURE = MotionPreset(MotionDuration.FAST, MotionEasing.ENTER)
    PAGE_OUT = MotionPreset(MotionDuration.FAST, MotionEasing.ENTER)
    BOARD = MotionPreset(MotionDuration.FAST, MotionEasing.ENTER)
    PIECE = MotionPreset(180, MotionEasing.STATE)
    SIDEBAR = MotionPreset(MotionDuration.BASE, MotionEasing.STATE)

    TOOLTIP_IN = MotionPreset(MotionDuration.FAST, MotionEasing.ENTER)
    TOOLTIP_OUT = MotionPreset(MotionDuration.INSTANT, MotionEasing.EXIT)

    OVERLAY_IN = MotionPreset(
        MotionDuration.BASE, MotionEasing.ENTER, MotionDistance.OVERLAY
    )
    OVERLAY_OUT = MotionPreset(
        MotionDuration.FAST, MotionEasing.EXIT, MotionDistance.SLIDE_SMALL
    )

    TOAST_IN = MotionPreset(
        MotionDuration.BASE, MotionEasing.ENTER, MotionDistance.SLIDE_SMALL
    )
    TOAST_OUT = MotionPreset(
        MotionDuration.FAST, MotionEasing.EXIT, MotionDistance.SLIDE_SMALL
    )

    PULSE = MotionPreset(MotionDuration.PULSE, MotionEasing.LOOP)
    SHIMMER = MotionPreset(MotionDuration.LOOP_SLOW, MotionEasing.LOOP)


class Motion:
    """Animation factory and the app's single motion policy.

    ``animate``/``animate_value`` keep at most one animation per
    ``(object, property)`` pair, so retargeting an in-flight tween starts from
    the current value instead of stacking queued animations.
    """

    _enabled: bool | None = None
    _mode: MotionMode = MotionMode.SYSTEM
    _speed: float = 1.0
    _running: dict[tuple[int, bytes], QPropertyAnimation] = {}

    # -- configuration ------------------------------------------------------

    @classmethod
    def set_enabled(cls, enabled: bool | None) -> None:
        """Force motion on/off; ``None`` restores the configured policy."""
        cls._enabled = None if enabled is None else bool(enabled)

    @classmethod
    def set_mode(cls, mode: MotionMode | str | None) -> None:
        """Set the user-facing motion mode."""
        if mode is None:
            cls._mode = MotionMode.SYSTEM
            return
        try:
            cls._mode = MotionMode(str(mode))
        except ValueError:
            cls._mode = MotionMode.SYSTEM

    @classmethod
    def mode(cls) -> MotionMode:
        return cls._mode

    @classmethod
    def set_speed(cls, speed: float) -> None:
        """Set a global design-speed multiplier (2.0 is twice as fast)."""
        cls._speed = max(0.1, min(4.0, float(speed)))

    @classmethod
    def speed(cls) -> float:
        return cls._speed

    @classmethod
    def scaled_duration(cls, duration: int) -> int:
        return max(1, int(round(duration / cls._speed)))

    @classmethod
    def interval(cls, milliseconds: int) -> int:
        """Scale a loop interval for the current motion speed."""
        return max(8, int(round(milliseconds / cls._speed)))

    # -- policy -------------------------------------------------------------

    @classmethod
    def enabled(cls) -> bool:
        """True when decorative motion should run."""
        return cls.should_animate()

    @classmethod
    def should_animate(cls, *, essential: bool = False) -> bool:
        """One policy for decorative and essential motion.

        Tests, offscreen runs and explicit dev overrides win first. A reduced
        mode keeps essential progress loops but removes decorative movement.
        """
        if cls._enabled is not None:
            return cls._enabled
        if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        app = QGuiApplication.instance()
        if app is not None and app.platformName() == "offscreen":
            return False
        if cls._mode is MotionMode.OFF:
            return False
        if cls._mode is MotionMode.REDUCED:
            return essential
        if (
            cls._mode is MotionMode.SYSTEM
            and cls.prefers_reduced_motion()
        ):
            return essential
        return True

    @classmethod
    def prefers_reduced_motion(cls) -> bool:
        """True when the OS accessibility settings ask for reduced motion."""
        app = QGuiApplication.instance()
        if app is None:
            return False
        try:
            hints = app.styleHints().accessibility()
            return hints.motionPreference() != Qt.MotionPreference.NoPreference
        except (AttributeError, RuntimeError):
            return False

    # -- one-shot property tweens ------------------------------------------

    @classmethod
    def animate(
        cls,
        target: QObject,
        prop: bytes,
        to: Any,
        *,
        duration: int = MotionDuration.FAST,
        easing: QEasingCurve.Type = MotionEasing.STATE,
        start: Any = None,
        preset: MotionPreset | None = None,
        parent: QObject | None = None,
        loops: int = 1,
        replace: bool = True,
        autostart: bool = True,
    ) -> QPropertyAnimation | None:
        """Tween ``prop`` on ``target``, replacing any animation on that pair."""
        if preset is not None:
            duration = preset.duration
            easing = preset.easing
        duration = cls.scaled_duration(duration)
        key = (id(target), bytes(prop))
        if replace:
            cls._take(key)
        if not cls.should_animate():
            target.setProperty(prop.decode(), to)
            return None

        animation = QPropertyAnimation(target, prop, parent or target)
        animation.setDuration(duration)
        animation.setEasingCurve(easing)
        animation.setLoopCount(loops)
        if start is not None:
            animation.setStartValue(start)
        animation.setEndValue(to)
        if replace:
            # Never run Python from QObject.destroyed: on macOS/PyQt6 that
            # executes while the QPropertyAnimation wrapper is being torn down
            # and can segfault. Dead entries are pruned lazily instead.
            animation.finished.connect(lambda: cls._forget(key, animation))
            cls._prune()
            cls._running[key] = animation
        if autostart:
            animation.start()
        return animation

    @classmethod
    def animate_value(
        cls,
        parent: QObject,
        start: Any,
        end: Any,
        on_value: Callable[[Any], None],
        *,
        duration: int = MotionDuration.FAST,
        easing: QEasingCurve.Type = MotionEasing.STATE,
        preset: MotionPreset | None = None,
        loops: int = 1,
        on_finished: Callable[[], None] | None = None,
    ) -> QVariantAnimation | None:
        """Tween a bare value (no Qt property) and feed it to ``on_value``."""
        if preset is not None:
            duration = preset.duration
            easing = preset.easing
        if not cls.should_animate():
            on_value(end)
            return None

        animation = QVariantAnimation(parent)
        animation.setDuration(cls.scaled_duration(duration))
        animation.setEasingCurve(easing)
        animation.setStartValue(start)
        animation.setEndValue(end)
        animation.setLoopCount(loops)
        animation.valueChanged.connect(on_value)
        if on_finished is not None:
            animation.finished.connect(on_finished)
        animation.start()
        return animation

    @classmethod
    def fade(
        cls,
        effect: QGraphicsOpacityEffect,
        start: float,
        end: float,
        *,
        preset: MotionPreset | None = None,
        duration: int = MotionDuration.FAST,
        easing: QEasingCurve.Type = MotionEasing.STATE,
        parent: QObject | None = None,
        replace: bool = True,
        autostart: bool = True,
    ) -> QPropertyAnimation | None:
        """Fade a graphics-opacity effect through the shared motion policy."""
        return cls.animate(
            effect,
            b"opacity",
            end,
            start=start,
            preset=preset,
            duration=duration,
            easing=easing,
            parent=parent,
            replace=replace,
            autostart=autostart,
        )

    # -- animation groups ---------------------------------------------------

    @classmethod
    def parallel(
        cls, parent: QObject, *animations
    ) -> QParallelAnimationGroup:
        group = QParallelAnimationGroup(parent)
        for animation in animations:
            if animation is not None:
                group.addAnimation(animation)
        return group

    @classmethod
    def sequence(
        cls, parent: QObject, *animations
    ) -> QSequentialAnimationGroup:
        group = QSequentialAnimationGroup(parent)
        for animation in animations:
            if animation is not None:
                group.addAnimation(animation)
        return group

    # -- scrolling ----------------------------------------------------------

    @classmethod
    def scroll_duration(cls, distance: float) -> int:
        return int(max(90, min(220, 90 + abs(distance) * 0.35)))

    @classmethod
    def scroll_response(cls) -> float:
        """Time constant in seconds for retargetable wheel scrolling."""
        return max(0.016, cls.scaled_duration(MotionDuration.SCROLL_FOLLOW) / 1000.0)

    @classmethod
    def scroll_follower(cls, bar: QScrollBar) -> ScrollFollower:
        """Return a retargetable eased follower for one scroll bar."""
        return ScrollFollower(bar)

    @classmethod
    def scroll_to(
        cls,
        bar: QScrollBar,
        value: int,
        *,
        duration: int | None = None,
    ) -> QPropertyAnimation | None:
        """Ease a scroll bar to ``value``, clamped to its valid range."""
        target = max(bar.minimum(), min(bar.maximum(), int(value)))
        if duration is None:
            duration = cls.scroll_duration(target - bar.value())
        return cls.animate(
            bar,
            b"value",
            target,
            duration=duration,
            easing=MotionEasing.ENTER,
        )

    @classmethod
    def stop(cls, target: QObject, prop: bytes) -> None:
        """Cancel a running tween without jumping to its end value."""
        cls._take((id(target), bytes(prop)))

    @staticmethod
    def stop_animation(animation: QAbstractAnimation | None) -> None:
        """Stop and release a tween or group obtained from this module."""
        if animation is None:
            return
        try:
            animation.stop()
            animation.deleteLater()
        except RuntimeError:
            pass

    # -- internals ----------------------------------------------------------

    @classmethod
    def _prune(cls) -> None:
        """Drop wrappers whose C++ animation was deleted without finishing."""
        for key, animation in list(cls._running.items()):
            if sip.isdeleted(animation):
                cls._running.pop(key, None)

    @classmethod
    def _take(cls, key: tuple[int, bytes]) -> QPropertyAnimation | None:
        animation = cls._running.pop(key, None)
        if animation is None:
            return None
        try:
            animation.stop()
            animation.deleteLater()
        except RuntimeError:
            pass
        return animation

    @classmethod
    def _forget(cls, key: tuple[int, bytes], animation: QPropertyAnimation, *, delete: bool = True) -> None:
        if cls._running.get(key) is animation:
            cls._running.pop(key, None)
        if delete:
            try:
                animation.deleteLater()
            except RuntimeError:
                pass


class ScrollFollower:
    """Retargetable eased follower for one scroll bar's integer value.

    Unlike a one-shot animation, repeated wheel notches extend one continuous
    approach target instead of restarting the easing. A single looping
    ``QVariantAnimation`` owned by the bar provides frame ticks; the follower
    stops itself as soon as it settles.
    """

    _TICKER_DURATION_MS = 1000

    def __init__(self, bar: QScrollBar) -> None:
        self._bar = bar
        self._value = float(bar.value())
        self._target = self._value
        self._clock = QElapsedTimer()
        self._ticker = QVariantAnimation(bar)
        self._ticker.setDuration(self._TICKER_DURATION_MS)
        self._ticker.setStartValue(0.0)
        self._ticker.setEndValue(1.0)
        self._ticker.setLoopCount(-1)
        self._ticker.valueChanged.connect(self._on_tick)

    @property
    def active(self) -> bool:
        return self._ticker.state() == QAbstractAnimation.State.Running

    @property
    def target(self) -> float:
        low, high = self._bar.minimum(), self._bar.maximum()
        return max(float(low), min(float(high), self._target))

    def retarget(self, target: float) -> None:
        low, high = self._bar.minimum(), self._bar.maximum()
        self._target = max(float(low), min(float(high), float(target)))
        if self.active:
            return
        self._value = float(self._bar.value())
        if abs(self._target - self._value) <= 0.5:
            return
        self._clock.restart()
        self._ticker.start()

    def cancel(self) -> None:
        if self.active:
            self._ticker.stop()
        try:
            self._value = float(self._bar.value())
        except RuntimeError:
            return
        self._target = self._value

    def _set_bar_value(self, value: float) -> bool:
        try:
            low, high = self._bar.minimum(), self._bar.maximum()
            current = self._bar.value()
        except RuntimeError:
            return False
        clamped = max(low, min(high, int(round(value))))
        if clamped != current:
            self._bar.setValue(clamped)
        return True

    def _on_tick(self, _progress: float) -> None:
        try:
            low, high = self._bar.minimum(), self._bar.maximum()
        except RuntimeError:
            self._ticker.stop()
            return
        self._target = max(float(low), min(float(high), self._target))
        self._value = max(float(low), min(float(high), self._value))
        if not Motion.should_animate():
            self._value = self._target
            self._set_bar_value(self._value)
            self._ticker.stop()
            return
        elapsed_ms = self._clock.restart() if self._clock.isValid() else 16
        dt = max(0.001, min(0.05, elapsed_ms / 1000.0))
        response = Motion.scroll_response()
        self._value += (self._target - self._value) * (
            1.0 - math.exp(-dt / response)
        )
        if abs(self._target - self._value) <= 0.5:
            self._value = self._target
            if self._set_bar_value(self._value):
                self._ticker.stop()
            return
        if not self._set_bar_value(self._value):
            self._ticker.stop()
