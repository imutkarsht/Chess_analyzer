# SPDX-License-Identifier: GPL-3.0-only
"""Pixmap-cached board rendering surface and piece glyph cache."""

from __future__ import annotations

import math
from pathlib import Path
from typing import TYPE_CHECKING

import chess
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtGui import (
    QColor,
    QFont,
    QPainter,
    QPen,
    QPixmap,
    QPixmapCache,
    QPolygonF,
)
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QWidget

from src.gui.board.textures import paint_board_square
from src.gui.styles import Styles
from src.utils.logger import logger

if TYPE_CHECKING:
    from src.gui.board.board import Board

SVG_FULL_SIZE = 390
SVG_MARGIN = 15
SVG_SQUARE_SIZE = 45
SVG_BOARD_BOUND = SVG_FULL_SIZE - SVG_MARGIN


def cached_piece_pixmap(
    theme_name: str,
    symbol: str,
    pixel_size: int,
    *,
    dpr: float = 2.0,
) -> QPixmap:
    """Render one source SVG into an exact-size square pixmap.

    The pixmap is the clipping boundary: Qt maps the source ``viewBox`` into
    the square, so artwork outside the viewBox can never spill into a
    neighbouring board square.
    """
    from src.gui.board.piece_themes import _load_theme_cached

    try:
        piece_paths = _load_theme_cached(theme_name)
    except (OSError, TypeError, ValueError) as exc:
        logger.error(f"Failed to load piece theme {theme_name!r}: {exc}")
        return QPixmap()

    file_path = piece_paths.get(symbol)
    if not file_path:
        return QPixmap()

    source = Path(file_path)
    try:
        stat = source.stat()
    except OSError as exc:
        logger.error(f"Piece SVG is missing for {theme_name!r}/{symbol!r}: {exc}")
        return QPixmap()

    size = max(1, int(pixel_size))
    key = (
        f"board-piece-v3|{theme_name}|{symbol}|{size}|{dpr:.2f}|"
        f"{stat.st_mtime_ns}|{stat.st_size}"
    )
    cached = QPixmapCache.find(key)
    if cached is not None and not cached.isNull():
        return cached

    renderer = QSvgRenderer(str(source))
    if not renderer.isValid():
        logger.error(f"Piece SVG is not renderable: {source}")
        return QPixmap()

    # Keep non-square canvases letterboxed instead of distorting them.
    renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        renderer.render(painter)
    finally:
        painter.end()
    pixmap.setDevicePixelRatio(dpr)
    QPixmapCache.insert(key, pixmap)
    return pixmap


class BoardCanvasWidget(QWidget):
    """Pixmap-cached board surface that avoids per-move SVG XML re-rasterizing."""

    def __init__(self, owner: Board) -> None:
        super().__init__(owner)
        self._owner = owner
        self._bg_key: tuple | None = None
        self._bg_pixmap = QPixmap()
        self._piece_cache_sig: tuple | None = None
        self._piece_pixmaps: dict[str, QPixmap] = {}

    @staticmethod
    def _square_edges(scale: float) -> list[int]:
        return [round((SVG_MARGIN + i * SVG_SQUARE_SIZE) * scale) for i in range(9)]

    def _get_background_pixmap(
        self,
        width: int,
        height: int,
        dpr: float,
        scale: float,
        colors: dict[str, str],
        texture: str,
        texture_strength: int,
        flipped: bool,
        show_coords: bool,
    ) -> QPixmap:
        bg_hex = Styles.COLOR_BACKGROUND
        coord_hex = Styles.COLOR_TEXT_SECONDARY
        key = (
            width,
            height,
            round(dpr, 2),
            colors["light"],
            colors["dark"],
            texture,
            texture_strength,
            bg_hex,
            coord_hex,
            flipped,
            show_coords,
        )
        if key == self._bg_key and not self._bg_pixmap.isNull():
            return self._bg_pixmap

        pixmap = QPixmap(max(1, round(width * dpr)), max(1, round(height * dpr)))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(QColor(bg_hex))

        painter = QPainter(pixmap)
        try:
            x_edges = self._square_edges(scale)
            y_edges = self._square_edges(scale)
            light_color = QColor(colors["light"])
            dark_color = QColor(colors["dark"])
            orientation = not flipped

            for file_idx in range(8):
                for rank_idx in range(8):
                    col = file_idx if orientation else 7 - file_idx
                    row = (7 - rank_idx) if orientation else rank_idx
                    is_light = (file_idx + rank_idx) % 2 == 1
                    rect = QRectF(
                        x_edges[col],
                        y_edges[row],
                        x_edges[col + 1] - x_edges[col],
                        y_edges[row + 1] - y_edges[row],
                    )
                    paint_board_square(
                        painter,
                        rect,
                        light_color if is_light else dark_color,
                        file_idx,
                        rank_idx,
                        texture,
                        texture_strength,
                    )

            if show_coords:
                painter.setPen(QColor(coord_hex))
                font = QFont("sans-serif")
                font.setPixelSize(max(6, round(10 * scale)))
                painter.setFont(font)
                margin_px = SVG_MARGIN * scale
                full_px = SVG_FULL_SIZE * scale
                for i in range(8):
                    file_letter = chess.FILE_NAMES[i if orientation else 7 - i]
                    file_rect = QRectF(
                        x_edges[i],
                        y_edges[8],
                        x_edges[i + 1] - x_edges[i],
                        max(1.0, full_px - y_edges[8]),
                    )
                    painter.drawText(
                        file_rect, Qt.AlignmentFlag.AlignCenter, file_letter
                    )

                    rank_number = str(8 - i if orientation else i + 1)
                    rank_rect = QRectF(
                        0.0,
                        y_edges[i],
                        max(1.0, margin_px),
                        y_edges[i + 1] - y_edges[i],
                    )
                    painter.drawText(
                        rank_rect, Qt.AlignmentFlag.AlignCenter, rank_number
                    )
        finally:
            painter.end()

        self._bg_key = key
        self._bg_pixmap = pixmap
        return pixmap

    def square_background_pixmap(self, square: int) -> QPixmap:
        """Return the cached background crop for *square* (for slide masks)."""
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return QPixmap()
        owner = self._owner
        dpr = max(1.0, float(self.devicePixelRatioF()))
        scale = min(w, h) / float(SVG_FULL_SIZE)
        bg = self._get_background_pixmap(
            w,
            h,
            dpr,
            scale,
            owner._render_board_colors,
            owner._render_board_texture,
            owner._render_board_texture_strength,
            owner.is_flipped,
            owner._show_coordinates,
        )
        x_edges = self._square_edges(scale)
        y_edges = self._square_edges(scale)
        f = chess.square_file(square)
        r = chess.square_rank(square)
        orientation = not owner.is_flipped
        col = f if orientation else 7 - f
        row = (7 - r) if orientation else r
        crop = bg.copy(
            round(x_edges[col] * dpr),
            round(y_edges[row] * dpr),
            max(1, round((x_edges[col + 1] - x_edges[col]) * dpr)),
            max(1, round((y_edges[row + 1] - y_edges[row]) * dpr)),
        )
        crop.setDevicePixelRatio(dpr)
        return crop

    def _piece_pixmap_for_symbol(
        self, theme_name: str, symbol: str, sq_px: int, dpr: float
    ) -> QPixmap:
        sig = (theme_name, sq_px, round(dpr, 2))
        if sig != self._piece_cache_sig:
            self._piece_cache_sig = sig
            self._piece_pixmaps.clear()
        pixmap = self._piece_pixmaps.get(symbol)
        if pixmap is None:
            pixmap = cached_piece_pixmap(theme_name, symbol, sq_px, dpr=dpr)
            self._piece_pixmaps[symbol] = pixmap
        return pixmap

    def _draw_best_move_arrow(
        self, painter: QPainter, uci: str, scale: float, orientation: bool
    ) -> None:
        try:
            from_sq = chess.parse_square(uci[:2])
            to_sq = chess.parse_square(uci[2:4])
        except ValueError:
            return

        def center(sq: int) -> tuple[float, float]:
            f = chess.square_file(sq)
            r = chess.square_rank(sq)
            col = f if orientation else 7 - f
            row = (7 - r) if orientation else r
            return (
                (SVG_MARGIN + col * SVG_SQUARE_SIZE + SVG_SQUARE_SIZE / 2) * scale,
                (SVG_MARGIN + row * SVG_SQUARE_SIZE + SVG_SQUARE_SIZE / 2) * scale,
            )

        x1, y1 = center(from_sq)
        x2, y2 = center(to_sq)
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1:
            return

        width = 14.0 * scale
        ux, uy = dx / length, dy / length
        sx, sy = x1 + ux * (width * 0.8), y1 + uy * (width * 0.8)
        ex, ey = x2 - ux * (width * 1.8), y2 - uy * (width * 1.8)
        arrow_w = width * 1.8
        px, py = -uy * arrow_w, ux * arrow_w

        color = QColor(Styles.COLOR_ACCENT)
        color.setAlphaF(0.40)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(color, width)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(pen)
        painter.drawLine(QPointF(sx, sy), QPointF(ex, ey))

        head = QPolygonF(
            [
                QPointF(x2 - ux * (width * 0.5), y2 - uy * (width * 0.5)),
                QPointF(ex + px, ey + py),
                QPointF(ex - px, ey - py),
            ]
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(head)
        painter.restore()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return

        owner = self._owner
        dpr = max(1.0, float(self.devicePixelRatioF()))
        scale = min(w, h) / float(SVG_FULL_SIZE)
        orientation = not owner.is_flipped

        painter = QPainter(self)
        try:
            bg = self._get_background_pixmap(
                w,
                h,
                dpr,
                scale,
                owner._render_board_colors,
                owner._render_board_texture,
                owner._render_board_texture_strength,
                owner.is_flipped,
                owner._show_coordinates,
            )
            painter.drawPixmap(0, 0, bg)

            x_edges = self._square_edges(scale)
            y_edges = self._square_edges(scale)

            last_move = owner._resolved_last_move()
            if last_move is not None:
                hl = QColor(Styles.COLOR_BOARD_HIGHLIGHT)
                hl.setAlphaF(0.35)
                for sq in (last_move.from_square, last_move.to_square):
                    f = chess.square_file(sq)
                    r = chess.square_rank(sq)
                    col = f if orientation else 7 - f
                    row = (7 - r) if orientation else r
                    painter.fillRect(
                        x_edges[col],
                        y_edges[row],
                        x_edges[col + 1] - x_edges[col],
                        y_edges[row + 1] - y_edges[row],
                        hl,
                    )

            premove_sqs = getattr(owner, "_premove_squares", None)
            premove_sel = getattr(owner, "_premove_selected_sq", None)
            pm_highlights = premove_sqs if premove_sqs is not None else (
                (premove_sel,) if premove_sel is not None else ()
            )
            if pm_highlights:
                color_attr = getattr(owner, "_premove_color_attr", "COLOR_BLUNDER")
                pm_color = QColor(getattr(Styles, color_attr, Styles.COLOR_BLUNDER))
                pm_color.setAlphaF(0.42)
                for sq in pm_highlights:
                    f = chess.square_file(sq)
                    r = chess.square_rank(sq)
                    col = f if orientation else 7 - f
                    row = (7 - r) if orientation else r
                    painter.fillRect(
                        x_edges[col],
                        y_edges[row],
                        x_edges[col + 1] - x_edges[col],
                        y_edges[row + 1] - y_edges[row],
                        pm_color,
                    )

            sq_px = max(1, round(SVG_SQUARE_SIZE * scale * dpr))
            piece_theme = owner._render_piece_theme
            hidden_sq = owner._drag_hidden_sq
            for sq, piece in owner.board.piece_map().items():
                if sq == hidden_sq:
                    continue
                pixmap = self._piece_pixmap_for_symbol(
                    piece_theme, piece.symbol(), sq_px, dpr
                )
                if pixmap.isNull():
                    continue
                f = chess.square_file(sq)
                r = chess.square_rank(sq)
                col = f if orientation else 7 - f
                row = (7 - r) if orientation else r
                dest = QRect(
                    x_edges[col],
                    y_edges[row],
                    x_edges[col + 1] - x_edges[col],
                    y_edges[row + 1] - y_edges[row],
                )
                painter.drawPixmap(dest, pixmap)

            if owner.dimmed:
                dim = QColor(Styles.COLOR_BOARD_DIM)
                dim.setAlphaF(0.10)
                painter.fillRect(
                    x_edges[0],
                    y_edges[0],
                    x_edges[8] - x_edges[0],
                    y_edges[8] - y_edges[0],
                    dim,
                )

            if owner.best_move_uci and owner._show_best_move_arrow:
                self._draw_best_move_arrow(
                    painter, owner.best_move_uci, scale, orientation
                )
        finally:
            painter.end()
