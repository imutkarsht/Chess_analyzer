# SPDX-License-Identifier: GPL-3.0-only
"""Overlay badges, legal-move dots, and square geometry helpers for the board."""

from __future__ import annotations

import chess
from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QColor

from src.gui.components import IconLabel
from src.gui.styles import Styles
from src.utils.logger import logger


class BoardOverlaysMixin:
    """Manages square grid mapping, legal-destination dots, and classification badges."""

    def _clear_overlays(self) -> None:
        """Remove overlay widgets immediately, not on a later event-loop turn."""
        while self.overlay_layout.count():
            child = self.overlay_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def draw_interactive_overlays(self) -> None:
        """Draw selection highlight, legal-move dots and the live classification badge."""
        self._clear_overlays()

        for r in range(8):
            self.overlay_layout.setRowStretch(r, 1)
        for c in range(8):
            self.overlay_layout.setColumnStretch(c, 1)

        if self.show_legal_moves and self.legal_destinations:
            sq_size = max(1, self.svg_widget.width() // 8)
            dot_size = max(12, int(sq_size * 0.35))
            for sq in self.legal_destinations:
                dot_color = self._legal_dot_color(sq)
                dot = IconLabel(
                    None,
                    size=dot_size,
                    fixed_size=True,
                    fallback="●",
                    fallback_size=dot_size,
                )
                dot.set_color(dot_color)
                r, col = self._sq_to_grid(sq)
                self.overlay_layout.addWidget(
                    dot, r, col, alignment=Qt.AlignmentFlag.AlignCenter
                )

        if self._show_classification:
            if self.config.classification_overlay == "last_move":
                self._draw_last_move_badge()
            elif not self.dimmed and self.config.classification_overlay == "game_move":
                self._draw_game_move_badge(self.current_move_index)

    def _draw_last_move_badge(self) -> None:
        if not self.last_move_classification or not self.board.move_stack:
            return

        from src.gui.resources import ResourceManager

        icon = ResourceManager().get_icon(self.last_move_classification)
        if icon.isNull():
            return

        badge = IconLabel(icon, size=32)
        badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        row, col = self._sq_to_grid(self.board.peek().to_square)
        self.overlay_layout.addWidget(
            badge, row, col, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
        )

    def draw_overlays(self, move_index: int) -> None:
        """Draw the classification badge for the replayed move at ``move_index``."""
        self._clear_overlays()
        self._draw_game_move_badge(move_index)

    def _draw_game_move_badge(self, move_index: int) -> None:
        """Place the move classification badge on the target square if visible."""
        if not self._show_classification:
            return
        if self.dimmed:
            # Variation/free-analysis positions have no game move at this index.
            return
        if self.config.classification_overlay != "game_move":
            return
        if move_index < 0 or move_index >= len(self.game_moves):
            return

        move = self.game_moves[move_index]
        if not move.classification:
            return

        from src.gui.resources import ResourceManager

        icon = ResourceManager().get_icon(move.classification)
        if icon.isNull():
            return

        try:
            to_sq = chess.parse_square(move.uci[2:4])
            row, col = self._sq_to_grid(to_sq)

            lbl = IconLabel(icon, size=32)
            lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

            for r in range(8):
                self.overlay_layout.setRowStretch(r, 1)
            for c in range(8):
                self.overlay_layout.setColumnStretch(c, 1)

            self.overlay_layout.addWidget(
                lbl, row, col, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
            )
        except Exception as e:
            logger.debug(f"Error drawing overlay: {e}")

    def _sq_to_grid(self, square: int) -> tuple[int, int]:
        rank = chess.square_rank(square)
        file = chess.square_file(square)
        if self.is_flipped:
            return rank, 7 - file
        return 7 - rank, file

    def _square_rect(self, square: int) -> QRect:
        margins = self.overlay_layout.contentsMargins()
        available_w = self.overlay_widget.width() - margins.left() - margins.right()
        available_h = self.overlay_widget.height() - margins.top() - margins.bottom()
        if available_w <= 0 or available_h <= 0:
            return QRect()
        cell = min(available_w, available_h) / 8
        row, col = self._sq_to_grid(square)
        return QRect(
            round(margins.left() + col * cell),
            round(margins.top() + row * cell),
            max(1, round(cell)),
            max(1, round(cell)),
        )

    def _square_color(self, square: int) -> str:
        from src.utils.config import ConfigManager

        config = ConfigManager()
        theme_name = self.config.board_theme or config.board_theme
        colors = Styles.get_board_colors(theme_name)
        file_idx = chess.square_file(square)
        rank_idx = chess.square_rank(square)
        is_light = (file_idx + rank_idx) % 2 == 1
        return colors["light"] if is_light else colors["dark"]

    def _legal_dot_color(self, square: int) -> str:
        """Return a high-contrast dot colour for the given board square."""
        sq_color = QColor(self._square_color(square))
        if sq_color.lightness() < 128:
            return Styles.COLOR_MOVE_DOT_ON_DARK
        return Styles.COLOR_MOVE_DOT_ON_LIGHT

    def _resolved_last_move(self) -> chess.Move | None:
        if not self._show_last_move:
            return None
        if self.board.move_stack:
            return self.board.move_stack[-1]
        if getattr(self, "last_move_uci", None):
            try:
                return chess.Move.from_uci(self.last_move_uci)
            except ValueError:
                return None
        return None
