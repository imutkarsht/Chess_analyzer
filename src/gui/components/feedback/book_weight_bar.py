# SPDX-License-Identifier: GPL-3.0-only
"""Compact single-value weight bar for local opening-book rows."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPainterPath
from PyQt6.QtWidgets import QWidget

from src.gui.styles import Styles
from src.i18n import tr


class BookWeightBar(QWidget):
    """Painter-owned proportion bar for a Polyglot move share."""

    def __init__(self, share: float, parent=None) -> None:
        super().__init__(parent)
        self.setFixedSize(112, 16)
        self._share = max(0.0, min(1.0, float(share)))
        self.setToolTip(
            tr("dialog.book_inspector.weight_tooltip", pct=f"{self._share * 100:.0f}")
        )

    def paintEvent(self, event) -> None:
        del event
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            bounds = QRectF(self.rect())
            clip = QPainterPath()
            clip.addRoundedRect(bounds, 4, 4)
            painter.setClipPath(clip)
            painter.fillRect(bounds, QColor(Styles.COLOR_SURFACE_LIGHT))

            fill_width = bounds.width() * self._share
            if fill_width > 0:
                painter.fillRect(
                    QRectF(bounds.left(), bounds.top(), fill_width, bounds.height()),
                    QColor(Styles.COLOR_ACCENT),
                )

            font = QFont(self.font())
            font.setPixelSize(10)
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(
                QColor(
                    Styles.on_accent_for(Styles.COLOR_ACCENT)
                    if self._share >= 0.5
                    else Styles.COLOR_TEXT_SECONDARY
                )
            )
            painter.drawText(
                bounds,
                Qt.AlignmentFlag.AlignCenter,
                f"{self._share * 100:.0f}%",
            )
        finally:
            painter.end()
