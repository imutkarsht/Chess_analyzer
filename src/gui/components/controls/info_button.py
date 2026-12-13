# SPDX-License-Identifier: GPL-3.0-only
"""Reusable icon-only help button for settings cards."""

from __future__ import annotations

from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant


class InfoButton(Button):
    """A compact ghost ⓘ button that opens a help dialog.

    One accessible control for every "what files does this need?" affordance;
    the tooltip doubles as the accessible name.
    """

    def __init__(self, tooltip: str, *, on_click=None, parent=None) -> None:
        super().__init__(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="info-circle",
            icon_position="only",
            tooltip=tooltip,
            on_click=on_click,
            parent=parent,
        )
        self.setFixedSize(34, 34)
        self.setAccessibleName(tooltip)


__all__ = ["InfoButton"]
