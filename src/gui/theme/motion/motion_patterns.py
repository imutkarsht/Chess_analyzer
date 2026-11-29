# SPDX-License-Identifier: GPL-3.0-only
"""Reusable motion recipes built from the core motion contract.

Patterns here own *choreography that is shared by more than one widget*.
Widget-specific animation stays with its widget. The core timing, policy and
primitive factories live in :mod:`src.gui.theme.motion.motion`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QAbstractAnimation, QObject
from PyQt6.QtWidgets import QGraphicsOpacityEffect

from src.gui.theme.motion.motion import Motion, MotionPreset, MotionPresets


def _discard(animation: QAbstractAnimation | None) -> None:
    if animation is None:
        return
    try:
        animation.stop()
        animation.deleteLater()
    except RuntimeError:
        pass


def fade_slide(
    parent: QObject,
    target: QObject,
    effect: QGraphicsOpacityEffect,
    prop: bytes,
    *,
    start: Any,
    end: Any,
    preset: MotionPreset,
    opacity_start: float = 0.0,
    opacity_end: float = 1.0,
    on_opacity: Callable[[float], None] | None = None,
) -> QAbstractAnimation | None:
    """Fade an opacity effect while tweening one target property.

    Used for popovers, toasts and overlays. The property can be ``geometry``,
    a custom float offset, or anything else the target exposes. When motion is
    disabled the final state is applied immediately and ``None`` is returned.
    """
    fade = Motion.fade(
        effect,
        opacity_start,
        opacity_end,
        preset=preset,
        replace=False,
        autostart=False,
    )
    slide = Motion.animate(
        target,
        prop,
        end,
        start=start,
        preset=preset,
        replace=False,
        autostart=False,
    )
    if fade is None or slide is None:
        _discard(fade)
        _discard(slide)
        target.setProperty(prop.decode(), end)
        effect.setOpacity(opacity_end)
        if on_opacity is not None:
            on_opacity(opacity_end)
        return None

    if on_opacity is not None:
        fade.valueChanged.connect(on_opacity)
    group = Motion.parallel(parent, fade, slide)
    group.start()
    return group


def pulse(
    effect: QGraphicsOpacityEffect,
    low: float,
    high: float,
    *,
    preset: MotionPreset = MotionPresets.PULSE,
) -> QAbstractAnimation | None:
    """Run a reversible breathing loop on an opacity effect.

    A single loop is an eased ``low -> high -> low`` sequence, so it never
    jumps from high back to the starting opacity.
    """
    if not Motion.should_animate():
        effect.setOpacity(high)
        return None

    effect.setOpacity(low)
    fade_in = Motion.fade(
        effect,
        low,
        high,
        preset=preset,
        replace=False,
        autostart=False,
    )
    fade_out = Motion.fade(
        effect,
        high,
        low,
        preset=preset,
        replace=False,
        autostart=False,
    )
    if fade_in is None or fade_out is None:
        _discard(fade_in)
        _discard(fade_out)
        effect.setOpacity(high)
        return None

    group = Motion.sequence(effect, fade_in, fade_out)
    group.setLoopCount(-1)
    group.start()
    return group


__all__ = ["fade_slide", "pulse"]
