# SPDX-License-Identifier: GPL-3.0-only
"""Visual previews for board and piece themes."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from src.constants import DEFAULT_BOARD_THEME
from src.gui.board.canvas import cached_piece_pixmap
from src.gui.styles import Styles

_THEME_PREVIEW_PLACEMENTS = (
    ("r", 0, 0),
    ("n", 1, 0),
    ("b", 2, 0),
    ("q", 3, 0),
    ("R", 0, 3),
    ("N", 1, 3),
    ("B", 2, 3),
    ("Q", 3, 3),
)

_CARD_PREVIEW_PLACEMENTS = (
    ("K", 0, 0),
    ("q", 1, 0),
    ("N", 0, 1),
    ("p", 1, 1),
)


def board_swatch(theme_name: str, size: int = 64) -> QPixmap:
    """A checkerboard swatch for a board theme."""
    colors = Styles.get_board_colors(theme_name)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cell = size / 4
    for row in range(4):
        for column in range(4):
            color = colors["light"] if (row + column) % 2 == 0 else colors["dark"]
            painter.fillRect(
                int(column * cell),
                int(row * cell),
                int(cell) + 1,
                int(cell) + 1,
                QColor(color),
            )
    painter.end()
    return pixmap


def _draw_piece(
    painter: QPainter,
    piece_theme: str,
    symbol: str,
    column: int,
    row: int,
    cell: float,
    dpr: float,
) -> None:
    pixel_size = max(1, round(cell * dpr))
    pixmap = cached_piece_pixmap(piece_theme, symbol, pixel_size, dpr=dpr)
    if pixmap.isNull():
        return
    painter.drawPixmap(QPointF(column * cell, row * cell), pixmap)


def piece_theme_preview(
    piece_theme: str,
    board_theme: str = DEFAULT_BOARD_THEME,
    size: int = 96,
) -> QPixmap:
    """A 2x2 board preview showing four pieces from a theme."""
    size = max(1, int(size))
    colors = Styles.get_board_colors(board_theme)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cell = size / 2
    for row in range(2):
        for column in range(2):
            fill = colors["light"] if (row + column) % 2 == 0 else colors["dark"]
            painter.fillRect(
                QRectF(column * cell, row * cell, cell, cell), QColor(fill)
            )
    for symbol, column, row in _CARD_PREVIEW_PLACEMENTS:
        _draw_piece(painter, piece_theme, symbol, column, row, cell, 1.0)
    painter.end()
    return pixmap


class BoardThemePreview(QWidget):
    """Live 4x4 board preview for the selected board and piece themes."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(QSize(220, 220))
        self.setMaximumSize(QSize(220, 220))
        self._board_theme = DEFAULT_BOARD_THEME
        self._piece_theme = "Standard"
        self.refresh()

    def set_themes(self, board_theme: str, piece_theme: str) -> None:
        self._board_theme = board_theme
        self._piece_theme = piece_theme
        self.refresh()

    def refresh(self) -> None:
        self.update()

    def paintEvent(self, event) -> None:
        del event
        side = min(self.width(), self.height())
        if side <= 0:
            return

        dpr = max(1.0, float(self.devicePixelRatioF()))
        cell = side / 4.0
        colors = Styles.get_board_colors(self._board_theme)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for row in range(4):
                for column in range(4):
                    fill = (
                        colors["light"]
                        if (row + column) % 2 == 0
                        else colors["dark"]
                    )
                    painter.fillRect(
                        QRectF(column * cell, row * cell, cell, cell),
                        QColor(fill),
                    )
            for symbol, column, row in _THEME_PREVIEW_PLACEMENTS:
                _draw_piece(
                    painter,
                    self._piece_theme,
                    symbol,
                    column,
                    row,
                    cell,
                    dpr,
                )
        finally:
            painter.end()
