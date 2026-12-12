# SPDX-License-Identifier: GPL-3.0-only
"""Visual previews for board and piece themes."""

from __future__ import annotations

from PyQt6.QtCore import QPointF, QRectF, QSize, Qt
from PyQt6.QtGui import QPainter, QPixmap
from PyQt6.QtWidgets import QWidget

from src.constants import (
    DEFAULT_BOARD_TEXTURE,
    DEFAULT_BOARD_TEXTURE_STRENGTH,
    DEFAULT_BOARD_THEME,
)
from src.gui.board.canvas import cached_piece_pixmap
from src.gui.board.textures import (
    normalize_board_texture,
    normalize_board_texture_strength,
    paint_board_square,
)
from src.gui.styles import Styles
from src.utils.config import ConfigManager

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


def _paint_preview_grid(
    painter: QPainter,
    colors: dict[str, str],
    grid_count: int,
    cell: float,
    texture: str,
    strength: int,
) -> None:
    for row in range(grid_count):
        for column in range(grid_count):
            is_light = (row + column) % 2 == 0
            color = colors["light"] if is_light else colors["dark"]
            paint_board_square(
                painter,
                QRectF(column * cell, row * cell, cell, cell),
                color,
                column,
                grid_count - 1 - row,
                texture,
                strength,
            )


def _resolved_strength(strength: int | None) -> int:
    raw = (
        strength
        if strength is not None
        else getattr(
            ConfigManager(),
            "board_texture_strength",
            DEFAULT_BOARD_TEXTURE_STRENGTH,
        )
    )
    return normalize_board_texture_strength(raw)


def board_swatch(
    theme_name: str,
    size: int = 64,
    *,
    texture: str | None = None,
    texture_strength: int | None = None,
) -> QPixmap:
    """A checkerboard swatch for a board theme."""
    colors = Styles.get_board_colors(theme_name)
    resolved_texture = normalize_board_texture(
        texture
        if texture is not None
        else getattr(ConfigManager(), "board_texture", DEFAULT_BOARD_TEXTURE)
    )
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _paint_preview_grid(
        painter,
        colors,
        4,
        size / 4.0,
        resolved_texture,
        _resolved_strength(texture_strength),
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


def board_texture_preview(
    texture: str,
    board_theme: str = DEFAULT_BOARD_THEME,
    size: int = 96,
    *,
    texture_strength: int | None = None,
) -> QPixmap:
    """A 2x2 textured board sample using *board_theme* colours."""
    size = max(1, int(size))
    colors = Styles.get_board_colors(board_theme)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    _paint_preview_grid(
        painter,
        colors,
        2,
        size / 2.0,
        normalize_board_texture(texture),
        _resolved_strength(texture_strength),
    )
    painter.end()
    return pixmap


def piece_theme_preview(
    piece_theme: str,
    board_theme: str = DEFAULT_BOARD_THEME,
    size: int = 96,
    *,
    texture: str | None = None,
    texture_strength: int | None = None,
) -> QPixmap:
    """A 2x2 board preview showing four pieces from a theme."""
    size = max(1, int(size))
    colors = Styles.get_board_colors(board_theme)
    resolved_texture = normalize_board_texture(
        texture
        if texture is not None
        else getattr(ConfigManager(), "board_texture", DEFAULT_BOARD_TEXTURE)
    )
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    cell = size / 2
    _paint_preview_grid(
        painter,
        colors,
        2,
        cell,
        resolved_texture,
        _resolved_strength(texture_strength),
    )
    for symbol, column, row in _CARD_PREVIEW_PLACEMENTS:
        _draw_piece(painter, piece_theme, symbol, column, row, cell, 1.0)
    painter.end()
    return pixmap


class BoardThemePreview(QWidget):
    """Live 4x4 board preview for the selected board, piece, and texture settings."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(QSize(220, 220))
        self.setMaximumSize(QSize(220, 220))
        self._board_theme = DEFAULT_BOARD_THEME
        self._board_texture = DEFAULT_BOARD_TEXTURE
        self._board_texture_strength = DEFAULT_BOARD_TEXTURE_STRENGTH
        self._piece_theme = "Standard"
        self.refresh()

    def set_themes(
        self,
        board_theme: str,
        piece_theme: str,
        board_texture: str | None = None,
        board_texture_strength: int | None = None,
    ) -> None:
        self._board_theme = board_theme
        self._piece_theme = piece_theme
        if board_texture is not None:
            self._board_texture = normalize_board_texture(board_texture)
        if board_texture_strength is not None:
            self._board_texture_strength = normalize_board_texture_strength(
                board_texture_strength
            )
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
            _paint_preview_grid(
                painter,
                colors,
                4,
                cell,
                self._board_texture,
                self._board_texture_strength,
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
