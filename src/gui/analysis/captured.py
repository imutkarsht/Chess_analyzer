# SPDX-License-Identifier: GPL-3.0-only
"""Captured pieces, material advantage, player header, and clock row widget."""

from __future__ import annotations

import chess
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QFrame, QHBoxLayout, QSizePolicy, QWidget

from src.gui.board.canvas import cached_piece_pixmap
from src.gui.components import (
    BadgeVariant,
    ClockLabel,
    IconLabel,
    Label,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.utils.layout import clear_layout
from src.utils.config import ConfigManager
from src.utils.format_utils import format_clock

_UNICODE_PIECES = {
    "p": "♟",
    "n": "♞",
    "b": "♝",
    "r": "♜",
    "q": "♛",
    "P": "♙",
    "N": "♘",
    "B": "♗",
    "R": "♖",
    "Q": "♕",
}


def _side_swatch_pixmap(side: str, size: int = 14, dpr: float = 2.0) -> QPixmap:
    """Render a crisp White or Black color indicator badge."""
    pm = QPixmap(int(round(size * dpr)), int(round(size * dpr)))
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    rect = QRectF(1.0, 1.0, size - 2.0, size - 2.0)
    if side == "white":
        fill = QColor(Styles.COLOR_PIECE_WHITE)
        border = QColor(Styles.COLOR_PIECE_BLACK)
    else:
        fill = QColor(Styles.COLOR_PIECE_BLACK)
        border = QColor(Styles.COLOR_TEXT_SECONDARY)
    painter.setBrush(fill)
    painter.setPen(QPen(border, 1.3))
    painter.drawRoundedRect(rect, 3.5, 3.5)
    painter.end()
    return pm


def _render_captured_piece_pixmap(
    theme_name: str,
    symbol: str,
    count: int,
    piece_px: int,
    slot_w: int,
    slot_h: int,
    *,
    dpr: float = 2.0,
) -> QPixmap:
    """Composite a miniature piece SVG with contrast shadow and optional count badge."""
    # `cached_piece_pixmap` takes physical pixels, so multiply logical `piece_px` by `dpr`.
    physical_px = max(1, int(round(piece_px * dpr)))
    base = cached_piece_pixmap(theme_name, symbol, physical_px, dpr=dpr)
    out = QPixmap(int(round(slot_w * dpr)), int(round(slot_h * dpr)))
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.GlobalColor.transparent)

    painter = QPainter(out)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    piece_x = 1.0
    piece_y = float(slot_h - piece_px) / 2.0 + (0.5 if count > 1 else 0.0)

    if not base.isNull():
        # Subtle shadow + gentle contrasting rim keep both white and black SVGs clear
        # across dark, OLED, and light themes.
        shadow = QPixmap(base.size())
        shadow.setDevicePixelRatio(dpr)
        shadow.fill(Qt.GlobalColor.transparent)
        sp = QPainter(shadow)
        sp.drawPixmap(0, 0, base)
        sp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        sp.fillRect(shadow.rect(), QColor(0, 0, 0, 150))
        sp.end()

        if QColor(Styles.COLOR_SURFACE).lightness() < 128 and symbol.islower():
            rim = QPixmap(base.size())
            rim.setDevicePixelRatio(dpr)
            rim.fill(Qt.GlobalColor.transparent)
            rp = QPainter(rim)
            rp.drawPixmap(0, 0, base)
            rp.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
            rp.fillRect(rim.rect(), QColor(255, 255, 255, 75))
            rp.end()
            for dx, dy in ((-0.7, 0.0), (0.7, 0.0), (0.0, -0.7), (0.0, 0.7)):
                painter.drawPixmap(QRectF(piece_x + dx, piece_y + dy, piece_px, piece_px), rim, QRectF(rim.rect()))

        # Deeper drop shadow lets SVG silhouettes pop directly against the board bar.
        painter.drawPixmap(QRectF(piece_x + 1.2, piece_y + 1.5, piece_px, piece_px), shadow, QRectF(shadow.rect()))
        painter.drawPixmap(QRectF(piece_x, piece_y, piece_px, piece_px), base, QRectF(base.rect()))
    else:
        fallback_font = QFont()
        fallback_font.setPixelSize(max(12, piece_px - 2))
        painter.setFont(fallback_font)
        color = QColor(Styles.COLOR_PIECE_WHITE if symbol.isupper() else Styles.COLOR_PIECE_BLACK)
        painter.setPen(color)
        painter.drawText(
            QRectF(piece_x, piece_y, piece_px, piece_px),
            int(Qt.AlignmentFlag.AlignCenter),
            _UNICODE_PIECES.get(symbol, "?"),
        )

    if count > 1:
        badge_d = max(12.0, round(piece_px * 0.45))
        bx = slot_w - badge_d - 0.5
        by = 0.5
        badge_rect = QRectF(bx, by, badge_d, badge_d)
        painter.setBrush(QColor(Styles.COLOR_ACCENT))
        painter.setPen(QPen(QColor(Styles.COLOR_SURFACE), 1.2))
        painter.drawEllipse(badge_rect)

        count_font = QFont()
        count_font.setPixelSize(max(8, int(badge_d) - 3))
        count_font.setBold(True)
        painter.setFont(count_font)
        painter.setPen(QColor(Styles.COLOR_ON_ACCENT))
        painter.drawText(badge_rect, int(Qt.AlignmentFlag.AlignCenter), str(count))

    painter.end()
    return out


class CapturedPiecesWidget(QFrame):
    """Board-edge bar displaying player identity, captured SVGs, material diff, and clock."""

    def __init__(self, side: str = "white"):
        super().__init__()
        self.side = side  # "white" or "black"
        self._compact = False
        self._fen: str | None = None
        self._clock_seconds: float | None = None
        self._active_turn = False
        self._player_full_text = ""
        self._capture_signature: tuple | None = None
        self._clock_style_key: tuple[str, bool, bool, bool] | None = None

        self.setObjectName("CapturedPiecesBar")
        self.setFrameStyle(QFrame.Shape.StyledPanel | QFrame.Shape.NoFrame)
        Styles.apply_transparent(self)

        layout = QHBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(2, 0, 2, 0)
        layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        # Player identity: White/Black swatch + Name (Elo)
        self.player_container = QWidget()
        self.player_container.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        Styles.apply_transparent(self.player_container)
        player_layout = QHBoxLayout(self.player_container)
        player_layout.setContentsMargins(0, 0, 2, 0)
        player_layout.setSpacing(6)

        swatch_px = 16
        self.side_swatch = IconLabel(
            _side_swatch_pixmap(self.side, size=swatch_px, dpr=self._dpr()),
            size=swatch_px,
            fixed_size=False,
            scaled=True,
        )
        self.side_swatch.setFixedSize(swatch_px, swatch_px)
        player_layout.addWidget(self.side_swatch)

        self.player_label = Label("", role=TextRole.SUBHEADING, size=15, weight=600, tone=TextTone.PRIMARY)
        self.player_label.setMinimumWidth(0)
        player_layout.addWidget(self.player_label)
        self.player_container.hide()
        layout.addWidget(self.player_container)

        # Borderless SVG captured pieces rendered directly on the bar
        self.pieces_tray = QFrame()
        self.pieces_tray.setObjectName("CapturedPiecesTray")
        Styles.apply_transparent(self.pieces_tray)
        self.pieces_layout = QHBoxLayout(self.pieces_tray)
        self.pieces_layout.setSpacing(3)
        self.pieces_layout.setContentsMargins(2, 0, 2, 0)
        self.pieces_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.pieces_tray.hide()
        layout.addWidget(self.pieces_tray)

        self.advantage_badge = StatusBadge(
            "",
            "neutral",
            variant=BadgeVariant.SOLID,
            font_size=13,
            weight=700,
            padding="2px 8px",
            radius=6,
        )
        self.advantage_badge.setSizePolicy(
            QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
        )
        self.advantage_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.advantage_badge.hide()
        layout.addWidget(self.advantage_badge)
        layout.addStretch(1)

        self.clock_label = ClockLabel(compact=self._compact)
        layout.addWidget(self.clock_label)

        self._apply_row_height()
        manager = ThemeManager.instance()
        manager.theme_changed.connect(self._on_theme_changed)
        manager.accent_changed.connect(self._on_theme_changed)

    def _on_theme_changed(self, *_args) -> None:
        try:
            self.refresh_styles()
        except RuntimeError:
            pass

    def _dpr(self) -> float:
        app = QApplication.instance()
        app_dpr = float(app.devicePixelRatio()) if app is not None else 1.0
        return max(1.0, float(self.devicePixelRatioF() or 1.0), app_dpr)

    def _active_piece_theme(self) -> str:
        try:
            return ConfigManager().piece_theme or "Standard"
        except Exception:
            return "Standard"

    def _apply_row_height(self) -> None:
        height = ThemeManager.scaled_px(38 if self._compact else 48)
        self.setMinimumHeight(height)
        self.setMaximumHeight(height)

    def set_compact(self, compact: bool) -> None:
        """Use the denser Explore-mode sizing without recreating the widget."""
        self._compact = compact
        self.clock_label.set_compact(compact)
        self.player_label.set_size(14 if compact else 15)
        swatch_px = 14 if compact else 16
        self.side_swatch.setFixedSize(swatch_px, swatch_px)
        self.side_swatch.set_icon(_side_swatch_pixmap(self.side, size=swatch_px, dpr=self._dpr()))
        self._apply_row_height()
        self._update_player_elide()
        self._capture_signature = None
        self._clock_style_key = None
        self.update_captured(self._fen)
        if self._clock_seconds is not None:
            self._apply_clock_style(self._clock_seconds)

    def set_player(self, name: str | None, elo: str | int | None = None) -> None:
        """Display player name, rating, and White/Black swatch on this board row."""
        clean = (name or "").strip()
        if not clean:
            self._player_full_text = ""
            self.player_label.setText("")
            self.player_container.hide()
            return
        elo_str = str(elo).strip() if elo not in (None, "", "?") else ""
        self._player_full_text = f"{clean} ({elo_str})" if elo_str else clean
        self.player_label.setToolTip(self._player_full_text)
        self.player_container.show()
        self._update_player_elide()

    def set_active_turn(self, active: bool) -> None:
        """Highlight this player's clock when it is their turn to move."""
        active_flag = bool(active)
        if active_flag == self._active_turn:
            return
        self._active_turn = active_flag
        self._clock_style_key = None
        if self._clock_seconds is not None:
            self._apply_clock_style(self._clock_seconds)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._update_player_elide()

    def _update_player_elide(self) -> None:
        if not self._player_full_text:
            return
        # Cap player label width so captures and clock always stay legible.
        avail = max(96, min(260, int(self.width() * 0.44) if self.width() > 0 else 210))
        measure_font = QFont(self.player_label.font())
        measure_font.setPixelSize(ThemeManager.scaled_px(14 if self._compact else 15))
        measure_font.setWeight(QFont.Weight.DemiBold)
        metrics = QFontMetrics(measure_font)
        self.player_label.setText(
            metrics.elidedText(self._player_full_text, Qt.TextElideMode.ElideRight, avail)
        )

    def update_captured(self, fen) -> None:
        """Update captured pieces display based on current FEN."""
        self._fen = fen
        if not fen:
            self._capture_signature = None
            clear_layout(self.pieces_layout)
            self.pieces_tray.hide()
            self.advantage_badge.hide()
            return

        theme_name = self._active_piece_theme()
        white_caps, black_caps, diff, cap_sig = self._capture_state(fen)
        signature = (cap_sig, theme_name, self._compact)
        if signature == self._capture_signature:
            return

        self._capture_signature = signature
        clear_layout(self.pieces_layout)

        adv = 0
        if self.side == "white":
            ordered = ["q", "r", "b", "n", "p"]
            for p in ordered:
                if p in white_caps:
                    self._add_piece_badge(theme_name, p, white_caps[p])
            if diff > 0:
                adv = diff
        else:
            ordered = ["Q", "R", "B", "N", "P"]
            for p in ordered:
                if p in black_caps:
                    self._add_piece_badge(theme_name, p, black_caps[p])
            if diff < 0:
                adv = -diff

        self.pieces_tray.setVisible(self.pieces_layout.count() > 0)
        if adv > 0:
            self.advantage_badge.setText(f"+{adv}")
            self.advantage_badge.show()
        else:
            self.advantage_badge.hide()

    @staticmethod
    def _capture_state(fen):
        """Return both sides' captures, the material diff, and a cache key."""
        starting_pieces = {
            "p": 8, "n": 2, "b": 2, "r": 2, "q": 1,
            "P": 8, "N": 2, "B": 2, "R": 2, "Q": 1,
        }
        current_pieces = {}
        board_part = fen.split(" ")[0]
        for char in board_part:
            if char.isalpha():
                current_pieces[char] = current_pieces.get(char, 0) + 1

        piece_values = {"p": 1, "n": 3, "b": 3, "r": 5, "q": 9}
        white_caps = {}
        black_caps = {}
        for p in ["p", "n", "b", "r", "q"]:
            count = starting_pieces[p] - current_pieces.get(p, 0)
            if count > 0:
                white_caps[p] = count
        for p in ["P", "N", "B", "R", "Q"]:
            count = starting_pieces[p] - current_pieces.get(p, 0)
            if count > 0:
                black_caps[p] = count

        white_score = sum(piece_values[p] * c for p, c in white_caps.items())
        black_score = sum(piece_values[p.lower()] * c for p, c in black_caps.items())
        diff = white_score - black_score
        signature = (tuple(sorted(white_caps.items())), tuple(sorted(black_caps.items())), diff)
        return white_caps, black_caps, diff, signature

    def _add_piece_badge(self, theme_name: str, symbol: str, count: int) -> None:
        piece_px = 22 if self._compact else 28
        slot_h = piece_px + 4
        slot_w = piece_px + (6 if count > 1 else 2)
        pm = _render_captured_piece_pixmap(
            theme_name,
            symbol,
            count,
            piece_px,
            slot_w,
            slot_h,
            dpr=self._dpr(),
        )
        badge = IconLabel(pm, size=slot_w, fixed_size=False, scaled=True)
        badge.setFixedSize(slot_w, slot_h)
        self.pieces_layout.addWidget(badge)

    def update_clock(self, seconds) -> None:
        """Update the clock label with the remaining time in seconds."""
        self._clock_seconds = seconds
        if seconds is None:
            self.clock_label.hide()
            return

        formatted = format_clock(seconds, compact_under=20.0)
        self.clock_label.setText(formatted)
        self._apply_clock_style(seconds)
        self.clock_label.show()

    def _apply_clock_style(self, seconds: float) -> None:
        style_key = (self.side, seconds <= 20.0, self._compact, self._active_turn)
        if style_key == self._clock_style_key:
            return
        self._clock_style_key = style_key
        if seconds <= 20.0:
            self.clock_label.refresh_styles(
                background=Styles.COLOR_BLUNDER,
                foreground=Styles.COLOR_ON_ACCENT,
                border=Styles.COLOR_BLUNDER,
            )
        else:
            bg = Styles.COLOR_SURFACE if self.side == "black" else Styles.COLOR_BACKGROUND
            fg = Styles.COLOR_TEXT_PRIMARY if self._active_turn else Styles.COLOR_TEXT_SECONDARY
            border = Styles.COLOR_ACCENT if self._active_turn else Styles.COLOR_BORDER
            self.clock_label.refresh_styles(background=bg, foreground=fg, border=border)

    def refresh_styles(self) -> None:
        self._apply_row_height()
        swatch_px = 14 if self._compact else 16
        self.side_swatch.set_icon(_side_swatch_pixmap(self.side, size=swatch_px, dpr=self._dpr()))
        self._capture_signature = None
        self._clock_style_key = None
        self._update_player_elide()
        self.update_captured(self._fen)
        if self._clock_seconds is not None:
            self._apply_clock_style(self._clock_seconds)


def side_turn_is_white(fen: str | None) -> bool:
    """Return True when White is to move for ``fen`` (defaults to True)."""
    if not fen:
        return True
    parts = fen.split(" ")
    if len(parts) > 1:
        return parts[1] == "w"
    return chess.Board(fen).turn == chess.WHITE
