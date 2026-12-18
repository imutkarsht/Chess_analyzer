# SPDX-License-Identifier: GPL-3.0-only
"""Small coloured chip used for captured pieces and material counts."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QLabel, QWidget

from src.gui.theme import ThemeManager


class ChipLabel(QLabel):
    """A compact text chip with explicit foreground and background colours.

    Use this for data-driven chips (captured pieces, material advantage) where
    the colours are not semantic text tones. The chip owns its QSS so callers
    do not construct styled labels inline.
    """

    clicked = pyqtSignal()
    closed = pyqtSignal()

    def __init__(
        self,
        text: str = "",
        *,
        foreground: str,
        background: str,
        font_size: int = 12,
        weight: int = 400,
        padding: str = "0px",
        radius: int = 4,
        margin_right: int = 0,
        clickable: bool = False,
        closeable: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._foreground = foreground
        self._background = background
        self._font_size = font_size
        self._weight = weight
        self._padding = padding
        self._radius = radius
        self._margin_right = margin_right
        self._clickable = bool(clickable)
        self._closeable = bool(closeable)
        if self._clickable or self._closeable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setAttribute(Qt.WidgetAttribute.WA_NoMousePropagation, True)
        ThemeManager.instance().theme_changed.connect(self._on_theme_changed)
        self.refresh_styles()

    def _in_close_zone(self, pos) -> bool:
        if not self._closeable:
            return False
        reserve = max(18, self.fontMetrics().horizontalAdvance(" ×") + 8)
        return pos.x() >= self.width() - reserve

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        if (
            self._clickable or self._closeable
        ) and event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        if (self._clickable or self._closeable) and event.button() == Qt.MouseButton.LeftButton:
            pos = event.position().toPoint()
            if self.rect().contains(pos):
                if self._in_close_zone(pos):
                    self.closed.emit()
                elif self._clickable:
                    self.clicked.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _on_theme_changed(self, *_args) -> None:
        try:
            self.refresh_styles()
        except RuntimeError:
            pass

    def set_colors(self, foreground: str, background: str) -> None:
        self._foreground = foreground
        self._background = background
        self.refresh_styles()

    def refresh_styles(self) -> None:
        margin = (
            f"margin-right: {self._margin_right}px;"
            if self._margin_right
            else ""
        )
        self.setStyleSheet(
            f"""
            QLabel {{
                color: {self._foreground};
                background-color: {self._background};
                font-size: {ThemeManager.scaled_px(self._font_size)}px;
                font-weight: {self._weight};
                padding: {self._padding};
                border-radius: {self._radius}px;
                {margin}
            }}
            """
        )
