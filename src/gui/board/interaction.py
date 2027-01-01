# SPDX-License-Identifier: GPL-3.0-only
"""Mouse, drag-and-drop, and wheel-navigation handling for the board widget."""

from __future__ import annotations

import time

import chess
from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtWidgets import QDialog

from src.gui.board.canvas import (
    SVG_BOARD_BOUND,
    SVG_FULL_SIZE,
    SVG_MARGIN,
    SVG_SQUARE_SIZE,
    cached_piece_pixmap,
)
from src.gui.board.promotion_dialog import PromotionDialog
from src.utils.sound_events import ILLEGAL_SOUND, resolve_played_move_sound


class BoardInteractionMixin:
    """Owns pointer hit-testing, piece dragging, click-to-move, and wheel stepping."""

    def eventFilter(self, obj, event):
        if obj is self.svg_widget:
            if (
                event.type() == QEvent.Type.Wheel
                and self._wheel_navigation
                and self._handle_wheel_event(event)
            ):
                return True
            if self.interactive:
                if (
                    event.type() == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.RightButton
                    and getattr(self, "_premove_mode", False)
                ):
                    self._premove_selected_sq = None
                    self._premove_squares = None
                    self.svg_widget.update()
                    self.premove_cleared.emit()
                    return True
                if (
                    event.type() == QEvent.Type.MouseButtonPress
                    and event.button() == Qt.MouseButton.LeftButton
                ):
                    self.handle_press(event.position().x(), event.position().y())
                    return True
                if event.type() == QEvent.Type.MouseMove:
                    if self.is_dragging or (event.buttons() & Qt.MouseButton.LeftButton):
                        self.handle_move(event.position().x(), event.position().y())
                        return True
                elif (
                    event.type() == QEvent.Type.MouseButtonRelease
                    and event.button() == Qt.MouseButton.LeftButton
                ):
                    self.handle_release(event.position().x(), event.position().y())
                    return True
        return super().eventFilter(obj, event)

    def _handle_wheel_event(self, event) -> bool:
        """Consume vertical wheel input and emit at most one navigation step."""
        modifiers = event.modifiers()
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
            return False

        phase = event.phase()
        if phase == Qt.ScrollPhase.ScrollMomentum:
            return True
        if phase == Qt.ScrollPhase.ScrollBegin:
            self._reset_wheel_accumulators()
            self._wheel_gesture_consumed = False
        elif phase == Qt.ScrollPhase.ScrollEnd:
            self._reset_wheel_accumulators()
            self._wheel_gesture_consumed = False
            return True

        pixel_delta = event.pixelDelta().y()
        angle_delta = event.angleDelta().y()
        if pixel_delta:
            step, crossed = self._accumulate_wheel(
                pixel_delta, threshold=50, attribute="_wheel_pixel_accum"
            )
        elif angle_delta:
            step, crossed = self._accumulate_wheel(
                angle_delta, threshold=120, attribute="_wheel_angle_accum"
            )
        else:
            # Horizontal-only wheel events belong to the page/other widgets.
            return False

        if not crossed:
            return True
        if phase != Qt.ScrollPhase.NoScrollPhase and self._wheel_gesture_consumed:
            return True
        if phase == Qt.ScrollPhase.NoScrollPhase and pixel_delta:
            now = time.monotonic()
            if (
                self._wheel_last_step_at is not None
                and now - self._wheel_last_step_at < 0.15
            ):
                return True
            self._wheel_last_step_at = now
        if phase != Qt.ScrollPhase.NoScrollPhase:
            self._wheel_gesture_consumed = True
        self.wheel_navigate.emit(step)
        return True

    def _accumulate_wheel(
        self, delta: int, *, threshold: int, attribute: str
    ) -> tuple[int, bool]:
        accumulated = getattr(self, attribute)
        if accumulated and (accumulated > 0) != (delta > 0):
            accumulated = 0
        accumulated += delta
        if abs(accumulated) < threshold:
            setattr(self, attribute, accumulated)
            return 0, False
        setattr(self, attribute, 0)
        return (-1 if accumulated > 0 else 1), True

    def _reset_wheel_accumulators(self) -> None:
        self._wheel_angle_accum = 0
        self._wheel_pixel_accum = 0

    def handle_press(self, x: float, y: float) -> None:
        sq = self._get_square_from_coords(x, y)
        if sq is None:
            return
        if getattr(self, "_editor_mode", False):
            self.square_clicked.emit(sq)
            return

        if getattr(self, "_premove_mode", False):
            piece = self.board.piece_at(sq)
            if self._premove_selected_sq is not None and sq != self._premove_selected_sq:
                from_sq = self._premove_selected_sq
                self._premove_selected_sq = None
                self.drag_start_pos = None
                self.premove_requested.emit(from_sq, sq)
                return
            if piece is not None and piece.color == self._premove_color:
                self._premove_selected_sq = sq
                self.drag_start_sq = sq
                self.drag_start_pos = (x, y)
                self.is_dragging = False
                self.svg_widget.update()
                return
            self._premove_selected_sq = None
            self.svg_widget.update()
            self.premove_cleared.emit()
            return

        piece = self.board.piece_at(sq)
        if piece and piece.color == self.board.turn:
            self.selected_square = sq
            self.legal_destinations = [
                m.to_square for m in self.board.legal_moves if m.from_square == sq
            ]
            self.drag_start_sq = sq
            self.drag_start_pos = (x, y)
            self.is_dragging = False
            self.draw_interactive_overlays()
        elif (
            self.config.click_to_move
            and self.selected_square is not None
            and sq in self.legal_destinations
        ):
            self.attempt_move(self.selected_square, sq)
        else:
            self.selected_square = None
            self.legal_destinations = []
            self.draw_interactive_overlays()

    def handle_move(self, x: float, y: float) -> None:
        if not self.config.drag_and_drop or self.drag_start_pos is None:
            return

        if not self.is_dragging:
            dx = x - self.drag_start_pos[0]
            dy = y - self.drag_start_pos[1]
            if dx * dx + dy * dy > 25:  # 5px threshold
                self.is_dragging = True
                self._start_drag_visuals()

        if self.is_dragging:
            sq_size = self._rendered_square_size()
            self.drag_piece_label.resize(int(round(sq_size)), int(round(sq_size)))
            self.drag_piece_label.move(int(round(x - sq_size / 2)), int(round(y - sq_size / 2)))

    def handle_release(self, x: float, y: float) -> None:
        if self.is_dragging:
            self.is_dragging = False
            self._drag_hidden_sq = None
            self.drag_piece_label.hide()

            sq = self._get_square_from_coords(x, y)
            if getattr(self, "_premove_mode", False):
                from_sq = self.drag_start_sq
                self.drag_start_pos = None
                if sq is not None and from_sq is not None and sq != from_sq:
                    self._premove_selected_sq = None
                    self.premove_requested.emit(from_sq, sq)
                else:
                    self.svg_widget.update()
                return
            if sq is not None and sq in self.legal_destinations:
                self.attempt_move(self.drag_start_sq, sq, animate=False)
                self.drag_start_pos = None
                return

            if sq is not None and sq != self.drag_start_sq:
                # Deliberate drop on a non-destination square: audible
                # rejection. Dropping the piece back on its origin square
                # is a cancel, not an illegal attempt, so it stays silent.
                self.sound_event.emit(ILLEGAL_SOUND)

            self.svg_widget.update()
            self.draw_interactive_overlays()

        self.drag_start_pos = None

    def _start_drag_visuals(self) -> None:
        piece = self.board.piece_at(self.drag_start_sq)
        if not piece:
            return

        sq_size = self._rendered_square_size()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        pixmap = cached_piece_pixmap(
            self._render_piece_theme,
            piece.symbol(),
            max(1, round(sq_size * dpr)),
            dpr=dpr,
        )
        self.drag_piece_label.set_icon(pixmap)

        # Hide the origin square piece during drag without mutating board state.
        self._drag_hidden_sq = self.drag_start_sq
        self.svg_widget.update()

        self.drag_piece_label.show()
        self.drag_piece_label.raise_()

    def _rendered_square_size(self) -> float:
        """Actual board square size matching SVG margin and aspect scaling."""
        min_dim = min(self.svg_widget.width(), self.svg_widget.height())
        return max(1.0, min_dim * SVG_SQUARE_SIZE / SVG_FULL_SIZE)

    def _get_square_from_coords(self, x: float, y: float) -> int | None:
        svg_w = self.svg_widget.width()
        svg_h = self.svg_widget.height()
        if svg_w <= 0 or svg_h <= 0:
            return None

        scale = svg_w / float(SVG_FULL_SIZE)
        svg_x = x / scale
        svg_y = y / scale

        if (
            svg_x < SVG_MARGIN
            or svg_x > SVG_BOARD_BOUND
            or svg_y < SVG_MARGIN
            or svg_y > SVG_BOARD_BOUND
        ):
            return None

        file_click = int((svg_x - SVG_MARGIN) // SVG_SQUARE_SIZE)
        rank_click = int((svg_y - SVG_MARGIN) // SVG_SQUARE_SIZE)

        if not self.is_flipped:
            file_idx = file_click
            rank_idx = 7 - rank_click
        else:
            file_idx = 7 - file_click
            rank_idx = rank_click

        if 0 <= file_idx <= 7 and 0 <= rank_idx <= 7:
            return chess.square(file_idx, rank_idx)
        return None

    def attempt_move(
        self, from_sq: int, to_sq: int, promotion: int | None = None, *, animate: bool = True
    ) -> None:
        piece = self.board.piece_at(from_sq)
        is_promo = (
            piece and piece.piece_type == chess.PAWN and chess.square_rank(to_sq) in (0, 7)
        )
        if is_promo and promotion is None:
            dlg = PromotionDialog(piece.color, self)
            if dlg.exec() == QDialog.DialogCode.Accepted:
                promotion = dlg.selected_piece
            else:
                self.update_board()
                self.draw_interactive_overlays()
                return

        move = chess.Move(from_sq, to_sq, promotion=promotion)
        if move in self.board.legal_moves:
            # Resolve before pushing: the flags need the pre-move position.
            event = resolve_played_move_sound(self.board, move)
            moving_pieces = self._moving_pieces(move) if animate else []
            self.board.push(move)
            self.selected_square = None
            self.legal_destinations = []
            # The engine arrow belongs to the position we just left.
            self.best_move_uci = None
            self.update_board()
            self.draw_interactive_overlays()
            self._start_piece_transition(moving_pieces)
            self.move_made.emit(self.board.fen())
            self.sound_event.emit(event)
        else:
            # A completed attempt that the rules rejected (stale book move,
            # programmatic replay mismatch). Audible feedback only; the
            # board state is untouched.
            self.sound_event.emit(ILLEGAL_SOUND)
