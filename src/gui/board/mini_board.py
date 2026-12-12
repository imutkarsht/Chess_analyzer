"""Shared, configurable mini chess board used across the app."""

from __future__ import annotations

from dataclasses import dataclass, replace

import chess
import chess.svg
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPixmap, QPixmapCache
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from src.backend.analysis.chess_utils import requires_chess960
from src.constants import DEFAULT_BOARD_TEXTURE_STRENGTH
from src.gui.board.textures import (
    normalize_board_texture,
    normalize_board_texture_strength,
    paint_board_square,
)
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.utils.config import ConfigManager


@dataclass(frozen=True)
class MiniBoardConfig:
    """Everything a mini board may vary between call sites."""

    size: int = 100
    orientation: chess.Color = chess.WHITE
    coordinates: bool = False
    chess960: bool = False
    board_theme: str | None = None
    board_texture: str | None = None
    board_texture_strength: int | None = None
    piece_theme: str | None = None
    show_border: bool = True
    border_width: int = 1
    border_radius: int = 6
    border_color: str | None = None
    background: str | None = None
    padding: int = 0
    last_move_uci: str | None = None
    last_move_san: str | None = None
    show_last_move: bool = True
    # History cards and drill-down rows hold the FEN *before* the played move;
    # import thumbnails hold the final FEN. Applying the move here keeps that
    # distinction out of every call site.
    fen_before_move: bool = False
    square_light: str | None = None
    square_dark: str | None = None


def _theme_name(config: MiniBoardConfig) -> str:
    return config.board_theme or ConfigManager().board_theme


def _texture_name(config: MiniBoardConfig) -> str:
    value = config.board_texture or getattr(ConfigManager(), "board_texture", None)
    return normalize_board_texture(value)


def _texture_strength(config: MiniBoardConfig) -> int:
    value = (
        config.board_texture_strength
        if config.board_texture_strength is not None
        else getattr(
            ConfigManager(),
            "board_texture_strength",
            DEFAULT_BOARD_TEXTURE_STRENGTH,
        )
    )
    return normalize_board_texture_strength(value)


def _piece_theme_name(config: MiniBoardConfig) -> str:
    return config.piece_theme or ConfigManager().piece_theme


def _resolved_colors(config: MiniBoardConfig) -> tuple[str, str]:
    colors = Styles.get_board_colors(_theme_name(config))
    return (
        config.square_light or colors["light"],
        config.square_dark or colors["dark"],
    )


def _last_move(
    board: chess.Board, config: MiniBoardConfig
) -> chess.Move | None:
    if not config.show_last_move:
        return None
    try:
        if config.last_move_uci:
            move = chess.Move.from_uci(config.last_move_uci)
            # A final FEN is already past the move, so legality cannot be
            # checked there; a pre-move FEN must still validate it.
            if not config.fen_before_move or move in board.legal_moves:
                return move
        if config.last_move_san and config.fen_before_move:
            return board.parse_san(config.last_move_san)
    except (ValueError, AssertionError):
        return None
    return None


def _display_position(
    fen: str, config: MiniBoardConfig
) -> tuple[chess.Board, chess.Move | None]:
    board = chess.Board(
        fen, chess960=config.chess960 or requires_chess960(fen)
    )
    last_move = _last_move(board, config)
    if last_move is not None and config.fen_before_move:
        board.push(last_move)
    return board, last_move


def _cache_key(fen: str, config: MiniBoardConfig, dpr: float) -> str:
    light, dark = _resolved_colors(config)
    return "|".join(
        (
            "mini-board-v3",
            fen,
            f"{dpr:.2f}",
            str(int(config.orientation)),
            str(config.size),
            str(int(config.coordinates)),
            str(int(config.chess960)),
            str(int(config.fen_before_move)),
            light,
            dark,
            _texture_name(config),
            str(_texture_strength(config)),
            _piece_theme_name(config),
            config.last_move_uci or "",
            config.last_move_san or "",
            str(int(config.show_last_move)),
        )
    )


def _square_top_left(
    square: chess.Square,
    orientation: chess.Color,
    margin: float,
    cell: float,
) -> tuple[float, float]:
    file_index = chess.square_file(square)
    rank_index = chess.square_rank(square)
    column = file_index if orientation == chess.WHITE else 7 - file_index
    row = (7 - rank_index) if orientation == chess.WHITE else rank_index
    return margin + column * cell, margin + row * cell


def _draw_coordinates(
    painter: QPainter,
    size: int,
    margin: float,
    cell: float,
    orientation: chess.Color,
) -> None:
    if margin <= 0:
        return
    font = QFont("sans-serif")
    font.setPixelSize(max(5, round(margin * 0.9)))
    painter.setFont(font)
    painter.setPen(QColor(chess.svg.DEFAULT_COLORS["coord"]))

    for file_index in range(8):
        column = file_index if orientation == chess.WHITE else 7 - file_index
        x = margin + column * cell
        text = chess.FILE_NAMES[file_index]
        painter.drawText(
            QRectF(x, size - margin, cell, margin),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
        painter.drawText(
            QRectF(x, 0, cell, margin),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )

    for rank_index in range(8):
        row = (7 - rank_index) if orientation == chess.WHITE else rank_index
        y = margin + row * cell
        text = str(rank_index + 1)
        painter.drawText(
            QRectF(0, y, margin, cell),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )
        painter.drawText(
            QRectF(size - margin, y, margin, cell),
            Qt.AlignmentFlag.AlignCenter,
            text,
        )


def render_mini_board_pixmap(
    fen: str,
    config: MiniBoardConfig | None = None,
    *,
    dpr: float = 1.0,
) -> QPixmap:
    """Render (or reuse) one mini board pixmap; safe for table delegates."""
    config = config or MiniBoardConfig()
    fen = fen or chess.STARTING_FEN
    dpr = max(1.0, float(dpr))
    key = _cache_key(fen, config, dpr)
    cached = QPixmapCache.find(key)
    if cached is not None and not cached.isNull():
        return cached

    try:
        board, last_move = _display_position(fen, config)
    except (ValueError, AssertionError):
        return QPixmap()

    margin = max(1, round(config.size * 15 / 390)) if config.coordinates else 0
    board_side = config.size - 2 * margin
    if board_side <= 0:
        return QPixmap()
    cell = board_side / 8.0

    light, dark = _resolved_colors(config)
    texture = _texture_name(config)
    texture_strength = _texture_strength(config)
    highlight_colors = chess.svg.DEFAULT_COLORS
    last_move_squares = (
        {last_move.from_square, last_move.to_square}
        if last_move is not None
        else set()
    )

    physical_size = max(1, round(config.size * dpr))
    pixmap = QPixmap(physical_size, physical_size)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(dpr)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        if margin:
            painter.fillRect(
                QRectF(0, 0, config.size, config.size),
                QColor(highlight_colors["margin"]),
            )

        for rank_index in range(8):
            for file_index in range(8):
                square = chess.square(file_index, rank_index)
                x, y = _square_top_left(
                    square, config.orientation, margin, cell
                )
                is_light = (file_index + rank_index) % 2 == 1
                fill = light if is_light else dark
                paint_board_square(
                    painter,
                    QRectF(x, y, cell, cell),
                    fill,
                    file_index,
                    rank_index,
                    texture,
                    texture_strength,
                )

                if square in last_move_squares:
                    highlight_key = (
                        "square light lastmove"
                        if is_light
                        else "square dark lastmove"
                    )
                    painter.fillRect(
                        QRectF(x, y, cell, cell),
                        QColor(highlight_colors[highlight_key]),
                    )

        from src.gui.board.canvas import cached_piece_pixmap

        piece_theme = _piece_theme_name(config)
        piece_size = max(1, round(cell * dpr))
        for square, piece in board.piece_map().items():
            piece_pixmap = cached_piece_pixmap(
                piece_theme, piece.symbol(), piece_size, dpr=dpr
            )
            if piece_pixmap.isNull():
                continue
            x, y = _square_top_left(square, config.orientation, margin, cell)
            painter.drawPixmap(
                QRectF(x, y, cell, cell),
                piece_pixmap,
                QRectF(piece_pixmap.rect()),
            )

        if config.coordinates:
            _draw_coordinates(
                painter, config.size, margin, cell, config.orientation
            )
    finally:
        painter.end()

    if not pixmap.isNull():
        QPixmapCache.insert(key, pixmap)
    return pixmap


class MiniBoardWidget(QFrame):
    """A static mini board for card layouts."""

    def __init__(
        self,
        fen: str = chess.STARTING_FEN,
        config: MiniBoardConfig | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("MiniBoardWidget")
        self._fen = fen or chess.STARTING_FEN
        self._config = config or MiniBoardConfig()
        self._last_render_dpr: float | None = None
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        Styles.apply_transparent(self._label)

        self._layout = QVBoxLayout(self)
        self._layout.setSpacing(0)
        self._layout.addWidget(self._label, 0, Qt.AlignmentFlag.AlignCenter)
        self._apply_geometry()

        manager = ThemeManager.instance()
        manager.theme_changed.connect(self._on_theme_changed)
        manager.accent_changed.connect(self._on_theme_changed)
        self.refresh_styles()

    @property
    def config(self) -> MiniBoardConfig:
        return self._config

    def _apply_geometry(self) -> None:
        border = self._config.border_width if self._config.show_border else 0
        inset = self._config.padding + border
        # QFrame's QSS border already insets contentsRect by border_width;
        # layout margins only add extra padding on top of the border.
        pad = self._config.padding
        self._layout.setContentsMargins(pad, pad, pad, pad)
        side = self._config.size + 2 * inset
        self.setFixedSize(side, side)
        self._label.setFixedSize(self._config.size, self._config.size)

    def set_position(
        self,
        fen: str,
        *,
        last_move_uci: str | None = None,
        last_move_san: str | None = None,
        orientation: chess.Color | None = None,
    ) -> None:
        self._fen = fen or chess.STARTING_FEN
        changes: dict = {
            "last_move_uci": last_move_uci,
            "last_move_san": last_move_san,
        }
        if orientation is not None:
            changes["orientation"] = orientation
        self._config = replace(self._config, **changes)
        self.refresh_styles()

    def set_config(self, config: MiniBoardConfig) -> None:
        self._config = config
        self._apply_geometry()
        self.refresh_styles()

    def _on_theme_changed(self, *_args) -> None:
        self.refresh_styles()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        if self._last_render_dpr != dpr:
            self.refresh_styles()

    def refresh_styles(self, *_args) -> None:
        dpr = max(1.0, float(self.devicePixelRatioF()))
        self._last_render_dpr = dpr
        self._label.setPixmap(
            render_mini_board_pixmap(self._fen, self._config, dpr=dpr)
        )
        background = self._config.background or Styles.COLOR_SURFACE
        border_color = self._config.border_color or Styles.COLOR_BORDER
        border = (
            f"{self._config.border_width}px solid {border_color}"
            if self._config.show_border
            else "none"
        )
        self.setStyleSheet(
            f"""
            QFrame#MiniBoardWidget {{
                background-color: {background};
                border: {border};
                border-radius: {self._config.border_radius}px;
            }}
            """
        )
