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
        Motion.stop_animation(fade)
        Motion.stop_animation(slide)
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
        Motion.stop_animation(fade_in)
        Motion.stop_animation(fade_out)
        effect.setOpacity(high)
        return None

    group = Motion.sequence(effect, fade_in, fade_out)
    group.setLoopCount(-1)
    group.start()
    return group


def animate_list_offsets(
    owner: QObject,
    start: list[float],
    targets: list[float],
    *,
    on_step: Callable[[list[float]], None],
    on_finished: Callable[[], None] | None = None,
    preset: MotionPreset = MotionPresets.STATE,
) -> QAbstractAnimation | None:
    """Tween vertical slot offsets during drag-reordering and drop settling."""
    if start == targets or not Motion.should_animate():
        on_step(list(targets))
        if on_finished is not None:
            on_finished()
        return None

    def tween(value: Any) -> None:
        progress = float(value)
        on_step(
            [
                begin + (end - begin) * progress
                for begin, end in zip(start, targets, strict=True)
            ]
        )

    def handle_finished() -> None:
        on_step(list(targets))
        if on_finished is not None:
            on_finished()

    return Motion.animate_value(
        owner,
        0.0,
        1.0,
        tween,
        preset=preset,
        on_finished=handle_finished,
    )


__all__ = ["animate_list_offsets", "fade_slide", "pulse"]
