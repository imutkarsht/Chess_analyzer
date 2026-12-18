# SPDX-License-Identifier: GPL-3.0-only
"""Deterministic palette colours for user-defined tags."""

from __future__ import annotations

from src.gui.styles import Styles

_TAG_TONES = (
    "ACCENT",
    "GOOD",
    "INACCURACY",
    "MISTAKE",
    "BRILLIANT",
    "GREAT",
    "EXCELLENT",
    "BOOK",
    "ENGINE_BUSY",
    "RESULT_DRAW",
)


def tag_colors(name: str) -> tuple[str, str]:
    """Return a readable ``(foreground, background)`` pair for a tag chip."""
    key = " ".join(str(name or "").strip().lstrip("#").casefold().split())
    if not key:
        return Styles.COLOR_TEXT_SECONDARY, Styles.COLOR_SURFACE_LIGHT
    index = sum(
        (position + 1) * ord(char) for position, char in enumerate(key)
    ) % len(_TAG_TONES)
    base = getattr(
        Styles, f"COLOR_{_TAG_TONES[index]}", Styles.COLOR_ACCENT
    )
    background = Styles.blend_hex(Styles.COLOR_SURFACE, base, 0.16)
    foreground = Styles.readable_color(base, Styles.COLOR_SURFACE, minimum=4.5)
    return foreground, background


__all__ = ["tag_colors"]
