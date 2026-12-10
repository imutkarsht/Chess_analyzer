# SPDX-License-Identifier: GPL-3.0-only
"""Motion contract and reusable motion recipes.

The public import path stays ``src.gui.theme.motion``. Core timing, easing,
presets and animation construction live in :mod:`.motion`; shared
choreography lives in :mod:`.motion_patterns`.
"""

from src.gui.theme.motion.motion import (
    Motion,
    MotionDistance,
    MotionDuration,
    MotionEasing,
    MotionInterval,
    MotionMode,
    MotionPreset,
    MotionPresets,
)
from src.gui.theme.motion.motion_patterns import animate_list_offsets, fade_slide, pulse

__all__ = [
    "Motion",
    "MotionDistance",
    "MotionDuration",
    "MotionEasing",
    "MotionInterval",
    "MotionMode",
    "MotionPreset",
    "MotionPresets",
    "animate_list_offsets",
    "fade_slide",
    "pulse",
]
