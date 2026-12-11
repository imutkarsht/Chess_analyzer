# SPDX-License-Identifier: GPL-3.0-only
"""Shared StatCard component built on the central Card primitive."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QWidget

from src.gui.components.display.card import Card, CardSize, CardVariant
from src.gui.components.display.icon_label import IconLabel
from src.gui.components.display.label import Label
from src.gui.styles import Styles
from src.gui.theme.typography import TextRole, TextTone
from src.gui.utils.assets import resolve_asset


class StatCard(Card):
    """Dashboard stat tile displaying title, primary figure, subtitle, and icon."""

    def __init__(
        self,
        title: str,
        value: object,
        subtitle: str | None = None,
        icon: str | None = None,
        color: str | None = None,
        clickable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            variant=CardVariant.DEFAULT,
            size=CardSize.LG,
            padding=(24, 20),
            spacing=8,
            clickable=clickable,
            elevation=1,
            object_name="StatCard",
            parent=parent,
        )
        self.clickable = clickable
        self.body_layout.setSpacing(8)

        header_layout = QHBoxLayout()
        header_layout.setContentsMargins(0, 0, 0, 0)
        self.lbl_title = Label(title, role=TextRole.CARD_TITLE)
        header_layout.addWidget(self.lbl_title)
        if icon:
            self._add_icon(header_layout, icon)
        else:
            header_layout.addStretch()
        self.body_layout.addLayout(header_layout)
        self.body_layout.addSpacing(4)

        self.lbl_value = Label(
            str(value),
            role=TextRole.STAT_LARGE,
            tone=Styles.get_tone_for_color(color),
        )
        self.body_layout.addWidget(self.lbl_value)

        self.lbl_sub: Label | None = None
        if subtitle:
            self.lbl_sub = Label(
                subtitle,
                role=TextRole.BODY,
                weight=500,
                tone=TextTone.SECONDARY,
                wrap=True,
            )
            self.body_layout.addWidget(self.lbl_sub)

    def _add_icon(self, layout: QHBoxLayout, icon: str) -> None:
        """Append an SVG/PNG asset icon (or fallback text) to the header strip."""
        if not icon.endswith((".png", ".svg")):
            icon_path = resolve_asset(f"{icon}.svg") or resolve_asset(f"{icon}.png")
        else:
            icon_path = resolve_asset(icon)

        layout.addStretch()
        if icon_path and Path(icon_path).exists():
            pixmap = QPixmap(icon_path)
            if not pixmap.isNull():
                layout.addWidget(IconLabel(pixmap, size=48))
                return
        layout.addWidget(IconLabel(None, size=48, fallback=icon, tone=TextTone.ACCENT))
