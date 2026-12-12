# SPDX-License-Identifier: GPL-3.0-only
"""Piece-slide and board-crossfade transition helpers for the board widget."""

from __future__ import annotations

import chess
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPalette, QPixmap
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QWidget

from src.gui.board.canvas import cached_piece_pixmap
from src.gui.components import IconLabel
from src.gui.theme import Motion, MotionPresets


class BoardTransitionsMixin:
    """Owns short piece-slide and snapshot cross-fade transitions on the board."""

    @staticmethod
    def _piece_pixmap(
        piece: chess.Piece, size: int, *, theme_name: str | None = None
    ) -> QPixmap:
        from src.gui.board.piece_themes import get_current_theme_name

        resolved_theme = theme_name or get_current_theme_name()
        return cached_piece_pixmap(
            resolved_theme,
            piece.symbol(),
            max(1, int(round(size * 2))),
            dpr=2.0,
        )

    def _moving_pieces(self, move: chess.Move) -> list[tuple[int, int, chess.Piece]]:
        piece = self.board.piece_at(move.from_square)
        if piece is None:
            return []
        moving = [(move.from_square, move.to_square, piece)]
        if (
            piece.piece_type == chess.KING
            and abs(
                chess.square_file(move.from_square)
                - chess.square_file(move.to_square)
            )
            == 2
        ):
            rank = chess.square_rank(move.from_square)
            kingside = move.to_square > move.from_square
            rook_from = chess.square(7 if kingside else 0, rank)
            rook_to = chess.square(5 if kingside else 3, rank)
            rook = self.board.piece_at(rook_from)
            if rook is not None:
                moving.append((rook_from, rook_to, rook))
        return moving

    def _start_piece_transition(
        self, moving: list[tuple[int, int, chess.Piece]]
    ) -> None:
        if not moving:
            return
        self._clear_board_transition()
        if (
            not Motion.should_animate()
            or not self.isVisible()
            or self.is_dragging
        ):
            return

        token = self._board_transition_token
        labels: list[IconLabel] = []
        masks: list[QWidget] = []
        animations = []
        for from_sq, to_sq, piece in moving:
            source = self._square_rect(from_sq)
            destination = self._square_rect(to_sq)
            if source.isEmpty() or destination.isEmpty():
                continue

            mask_pixmap = self.svg_widget.square_background_pixmap(to_sq)
            if not mask_pixmap.isNull():
                mask = IconLabel(
                    mask_pixmap,
                    size=1,
                    fixed_size=False,
                    scaled=True,
                    parent=self.board_container,
                )
            else:
                mask = QWidget(self.board_container)
                mask.setAutoFillBackground(True)
                palette = mask.palette()
                palette.setColor(
                    QPalette.ColorRole.Window,
                    QColor(self._square_color(to_sq)),
                )
                mask.setPalette(palette)
            mask.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            mask.setGeometry(destination)
            mask.show()
            mask.raise_()
            masks.append(mask)

            pixmap = self._piece_pixmap(
                piece, source.width(), theme_name=self._render_piece_theme
            )
            if pixmap.isNull():
                continue
            label = IconLabel(
                pixmap,
                size=1,
                fixed_size=False,
                scaled=True,
                parent=self.board_container,
            )
            label.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
            label.setGeometry(source)
            label.show()
            label.raise_()
            labels.append(label)

            animation = Motion.animate(
                label,
                b"geometry",
                destination,
                start=source,
                preset=MotionPresets.PIECE,
                replace=False,
                autostart=False,
            )
            if animation is not None:
                animations.append(animation)

        if not animations:
            for widget in (*labels, *masks):
                widget.deleteLater()
            return

        group = Motion.parallel(self.board_container, *animations)
        self._piece_transition_group = group
        self._piece_transition_labels = labels
        self._piece_transition_masks = masks
        group.finished.connect(
            lambda: self._finish_piece_transition(token)
        )
        group.start()

    def _finish_piece_transition(self, token: int) -> None:
        if token != self._board_transition_token:
            return
        self._clear_piece_transition()

    def _clear_piece_transition(self) -> None:
        group = self._piece_transition_group
        self._piece_transition_group = None
        labels, self._piece_transition_labels = self._piece_transition_labels, []
        masks, self._piece_transition_masks = self._piece_transition_masks, []
        if group is not None:
            Motion.stop_animation(group)
        for widget in (*labels, *masks):
            try:
                widget.hide()
                widget.deleteLater()
            except RuntimeError:
                pass

    def _start_board_transition(self) -> None:
        self._clear_board_transition()
        if (
            not Motion.should_animate()
            or not self.isVisible()
            or self.is_dragging
            or self.drag_piece_label.isVisible()
        ):
            return
        if self.board_container.width() <= 0 or self.board_container.height() <= 0:
            return
        snapshot = self.board_container.grab()
        if snapshot.isNull():
            return

        overlay = IconLabel(
            snapshot,
            size=1,
            fixed_size=False,
            scaled=True,
            parent=self.board_container,
        )
        overlay.setObjectName("BoardTransitionOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        overlay.setGeometry(self.board_container.rect())
        overlay.show()
        overlay.raise_()

        effect = QGraphicsOpacityEffect(overlay)
        effect.setOpacity(1.0)
        overlay.setGraphicsEffect(effect)

        token = self._board_transition_token
        animation = Motion.fade(
            effect,
            1.0,
            0.0,
            preset=MotionPresets.BOARD,
        )
        if animation is None:
            overlay.deleteLater()
            return
        animation.finished.connect(lambda: self._finish_board_transition(token))
        self._board_transition_overlay = overlay
        self._board_transition_effect = effect
        self._board_transition_animation = animation

    def _finish_board_transition(self, token: int) -> None:
        if token != self._board_transition_token:
            return
        self._clear_board_transition()

    def _clear_board_transition(self) -> None:
        """Remove the snapshot cross-fade and cancel its animation."""
        self._board_transition_token += 1
        animation = self._board_transition_animation
        self._board_transition_animation = None
        effect = self._board_transition_effect
        self._board_transition_effect = None
        overlay = self._board_transition_overlay
        self._board_transition_overlay = None
        Motion.stop_animation(animation)
        if effect is not None:
            Motion.stop(effect, b"opacity")
        if overlay is not None:
            try:
                overlay.hide()
                overlay.deleteLater()
            except RuntimeError:
                pass
        self._clear_piece_transition()
