"""The single chess board widget used by every page.

Page differences — interactivity, overlays, eval bar, themes — are expressed with
:class:`BoardConfig`. Pages instantiate ``Board`` with a config and connect its
signals; they never subclass it or re-implement its interaction handling.
"""

import math
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Literal

import chess
from defusedxml.ElementTree import fromstring as safe_fromstring
from PyQt6.QtCore import QByteArray, QEvent, QRect, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPalette, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtSvgWidgets import QSvgWidget
from PyQt6.QtWidgets import (
    QDialog,
    QGraphicsOpacityEffect,
    QGridLayout,
    QSizePolicy,
    QWidget,
)

from src.gui.board.eval_bar import EvalBarWidget
from src.gui.board.promotion_dialog import PromotionDialog
from src.gui.board.svg_board import add_svg_rect, add_svg_use
from src.gui.components import IconLabel
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets
from src.utils.logger import logger

ClassificationOverlay = Literal["none", "game_move", "last_move"]


@dataclass(frozen=True)
class BoardConfig:
    """Behaviour switches for one board instance.

    These describe the board's *initial* state and its rendering policy. Runtime
    methods (``load_game``, ``set_interactive``) still override state as the page
    drives the session.
    """

    # Interaction
    interactive: bool = True
    drag_and_drop: bool = True
    click_to_move: bool = True
    show_legal_moves: bool = True
    # Opt-in: only the analysis board advertises wheel navigation.
    wheel_navigation: bool = False

    # Appearance. None follows the global setting; an explicit bool pins it.
    show_coordinates: bool | None = None
    show_last_move: bool | None = None
    show_eval_bar: bool | None = None
    board_theme: str | None = None
    piece_theme: str | None = None

    # Analysis annotations
    show_best_move_arrow: bool | None = None
    # "game_move" draws the classification of the move being replayed; "last_move"
    # draws the badge for the move just played (live exploration).
    classification_overlay: ClassificationOverlay = "game_move"
    # None follows the global setting; an explicit bool pins the overlay on or off.
    show_classification_overlay: bool | None = None

    # Rules
    chess960: bool = False


class Board(QWidget):
    """Interactive chess board with playback, annotation and free-play modes."""

    move_made = pyqtSignal(str)  # Emits board FEN after any move is played
    board_side_changed = pyqtSignal(int)  # Emits the rendered square board size
    wheel_navigate = pyqtSignal(int)  # -1 previous move, +1 next move

    def __init__(self, config: BoardConfig | None = None, parent=None):
        super().__init__(parent)
        self.config = config or BoardConfig()

        self.board = chess.Board(chess960=self.config.chess960)
        self.is_flipped = False  # False = White bottom, True = Black bottom
        self.is_chess960 = self.config.chess960
        self._last_board_side = 0

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.svg_widget = QSvgWidget()

        self.eval_bar = EvalBarWidget()
        self.eval_bar.setParent(self)

        # Board Container (Stack Layout for Overlays)
        self.board_container = QWidget(self)
        self.board_layout = QGridLayout(self.board_container)
        self.board_layout.setContentsMargins(0, 0, 0, 0)
        self.board_layout.setSpacing(0)

        # SVG Widget (Layer 0)
        self.board_layout.addWidget(self.svg_widget, 0, 0)
        self.board_layout.setRowStretch(0, 1)
        self.board_layout.setColumnStretch(0, 1)

        # Overlay Widget (Layer 1)
        self.overlay_widget = QWidget()
        # Clicks belong to the SVG layer underneath.
        self.overlay_widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.overlay_widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.overlay_layout = QGridLayout(self.overlay_widget)
        self.overlay_layout.setContentsMargins(0, 0, 0, 0)
        self.overlay_layout.setSpacing(0)

        self.board_layout.addWidget(self.overlay_widget, 0, 0)

        # Replay state
        self.current_move_index = -1
        self.game_moves = []

        # Interactive play state
        self.interactive = self.config.interactive
        self.show_legal_moves = self.config.show_legal_moves
        self.selected_square = None
        self.legal_destinations = []

        # Analysis annotations
        self.best_move_uci = None
        self.dimmed = False
        self.last_move_classification = None
        # Resolved from BoardConfig + the global appearance settings in update_board().
        self._show_coordinates = True
        self._show_classification = True
        self._show_last_move = True
        self._show_best_move_arrow = True
        self._show_eval_bar = True
        # Hosts (analysis page, explorer) decide when the bar is meaningful;
        # the setting only controls whether it may appear at all.
        self._eval_bar_host_visible = True
        self._wheel_navigation = False
        self._wheel_angle_accum = 0
        self._wheel_pixel_accum = 0
        self._wheel_gesture_consumed = False
        self._wheel_last_step_at: float | None = None

        # Drag and drop floating piece visual
        self.drag_piece_label = IconLabel(
            None,
            size=1,
            fixed_size=False,
            scaled=True,
            parent=self.board_container,
        )
        self.drag_piece_label.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )
        self.drag_piece_label.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground
        )
        self.drag_piece_label.hide()
        self.is_dragging = False
        self.drag_start_sq = None
        self.drag_start_pos = None

        # Snapshot overlay used for a short cross-fade between positions.
        self._board_transition_overlay: IconLabel | None = None
        self._board_transition_effect: QGraphicsOpacityEffect | None = None
        self._board_transition_animation = None
        self._board_transition_token = 0
        self._piece_transition_group = None
        self._piece_transition_labels: list[IconLabel] = []
        self._piece_transition_masks: list[QWidget] = []

        # Intercept mouse events on the SVG layer
        self.svg_widget.installEventFilter(self)

        self.update_board()

    def showEvent(self, event):
        """Position eval_bar and board_container the first time we appear."""
        super().showEvent(event)
        self._enforce_square_board()

    def resizeEvent(self, event):
        """Keep the chessboard square and align the eval bar to its height."""
        super().resizeEvent(event)
        self._enforce_square_board()

    def _enforce_square_board(self):
        eval_visible = hasattr(self, "eval_bar") and self.eval_bar.isVisible()
        eval_w = self.eval_bar.width() if eval_visible else 0
        gap = 6 if eval_visible else 0
        total_eval_space = eval_w + gap
        avail_w = max(0, self.width() - total_eval_space)
        avail_h = self.height()
        if avail_w <= 0 or avail_h <= 0:
            return
        side = min(avail_w, avail_h)
        if side <= 0:
            return
        x_board = total_eval_space + (avail_w - side) // 2
        y_board = (avail_h - side) // 2
        self.board_container.setGeometry(x_board, y_board, side, side)
        if eval_visible:
            self.eval_bar.setGeometry(max(0, x_board - eval_w - gap), y_board, eval_w, side)
        overlay = getattr(self, "_board_transition_overlay", None)
        if overlay is not None:
            overlay.setGeometry(self.board_container.rect())
        if getattr(self, "_piece_transition_group", None) is not None:
            self._clear_piece_transition()

        margin = int(side * 15 / 390)
        self.overlay_layout.setContentsMargins(margin, margin, margin, margin)
        if side != self._last_board_side:
            self._last_board_side = side
            self.board_side_changed.emit(side)

    # ------------------------------------------------------------------ Mouse & Move Interactions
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
                    and event.button() == Qt.MouseButton.LeftButton
                ):
                    self.handle_press(event.position().x(), event.position().y())
                    return True
                elif event.type() == QEvent.Type.MouseMove:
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
        """Consume vertical wheel input and emit at most one navigation step.

        Trackpads send many small pixel deltas per gesture; classic wheels send
        120-unit notches. Phased gestures get one step until the gesture ends,
        while phase-less pixel streams use a short cooldown. Returns ``True``
        for a consumed event so the surrounding page does not scroll.
        """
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

    def handle_press(self, x, y):
        sq = self._get_square_from_coords(x, y)
        if sq is None:
            return

        piece = self.board.piece_at(sq)

        # Start drag or select if it's our piece
        if piece and piece.color == self.board.turn:
            self.selected_square = sq
            self.legal_destinations = [
                m.to_square for m in self.board.legal_moves if m.from_square == sq
            ]
            self.drag_start_sq = sq
            self.drag_start_pos = (x, y)
            self.is_dragging = False
            self.draw_interactive_overlays()
        else:
            # Click to move
            if (
                self.config.click_to_move
                and self.selected_square is not None
                and sq in self.legal_destinations
            ):
                self.attempt_move(self.selected_square, sq)
            else:
                self.selected_square = None
                self.legal_destinations = []
                self.draw_interactive_overlays()

    def handle_move(self, x, y):
        if not self.config.drag_and_drop or self.drag_start_pos is None:
            return

        if not self.is_dragging:
            dx = x - self.drag_start_pos[0]
            dy = y - self.drag_start_pos[1]
            if dx * dx + dy * dy > 25:  # 5px threshold
                self.is_dragging = True
                self._start_drag_visuals()

        if self.is_dragging:
            sq_size = self.svg_widget.width() / 8
            self.drag_piece_label.resize(int(sq_size), int(sq_size))
            self.drag_piece_label.move(int(x - sq_size / 2), int(y - sq_size / 2))

    def handle_release(self, x, y):
        if self.is_dragging:
            self.is_dragging = False
            self.drag_piece_label.hide()

            sq = self._get_square_from_coords(x, y)
            if sq is not None and sq in self.legal_destinations:
                self.attempt_move(self.drag_start_sq, sq, animate=False)
                self.drag_start_pos = None
                return

            # Snap back, restore piece visual
            self.update_board()
            self.draw_interactive_overlays()

        self.drag_start_pos = None

    def _start_drag_visuals(self):
        from src.gui.board.piece_themes import _load_theme_cached, get_current_theme_name

        piece = self.board.piece_at(self.drag_start_sq)
        if not piece:
            return

        pieces = _load_theme_cached(get_current_theme_name())
        g_content = pieces.get(piece.symbol(), "")
        svg_str = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45">{g_content}</svg>'

        sq_size = self.svg_widget.width() / 8
        renderer = QSvgRenderer(QByteArray(svg_str.encode("utf-8")))
        pixmap = QPixmap(int(sq_size), int(sq_size))
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        self.drag_piece_label.set_icon(pixmap)

        # Hide original piece temporarily and re-render board
        self.board.remove_piece_at(self.drag_start_sq)
        try:
            self.update_board()
        finally:
            self.board.set_piece_at(self.drag_start_sq, piece)

        self.drag_piece_label.show()
        self.drag_piece_label.raise_()

    def _get_square_from_coords(self, x, y):
        svg_w = self.svg_widget.width()
        svg_h = self.svg_widget.height()
        if svg_w <= 0 or svg_h <= 0:
            return None

        scale = svg_w / 390.0
        svg_x = x / scale
        svg_y = y / scale

        margin = 15
        square = 45
        if svg_x < margin or svg_x > 375 or svg_y < margin or svg_y > 375:
            return None

        file_click = int((svg_x - margin) // square)
        rank_click = int((svg_y - margin) // square)

        if not self.is_flipped:
            file_idx = file_click
            rank_idx = 7 - rank_click
        else:
            file_idx = 7 - file_click
            rank_idx = rank_click

        if 0 <= file_idx <= 7 and 0 <= rank_idx <= 7:
            return chess.square(file_idx, rank_idx)
        return None

    def attempt_move(self, from_sq, to_sq, promotion=None, *, animate: bool = True):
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

    def _clear_overlays(self) -> None:
        """Remove overlay widgets immediately, not on a later event-loop turn."""
        while self.overlay_layout.count():
            child = self.overlay_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def draw_interactive_overlays(self):
        """Draw selection highlight, legal-move dots and the live classification badge."""
        self._clear_overlays()

        for r in range(8):
            self.overlay_layout.setRowStretch(r, 1)
        for c in range(8):
            self.overlay_layout.setColumnStretch(c, 1)

        # Legal move dots — use a colour that contrasts with each destination
        # square so the dots remain visible on every board theme and accent.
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
                # Trigger the fallback glyph with the resolved colour.
                dot.set_color(dot_color)
                r, col = self._sq_to_grid(sq)
                self.overlay_layout.addWidget(
                    dot, r, col, alignment=Qt.AlignmentFlag.AlignCenter
                )

        if self._show_classification and self.config.classification_overlay == "last_move":
            self._draw_last_move_badge()

    def _draw_last_move_badge(self):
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

    def _sq_to_grid(self, square):
        rank = chess.square_rank(square)
        file = chess.square_file(square)
        if self.is_flipped:
            return rank, 7 - file
        return 7 - rank, file

    def _legal_dot_color(self, square: int) -> str:
        """Return a high-contrast dot colour for the given board square."""
        from src.utils.config import ConfigManager

        config = ConfigManager()
        theme_name = self.config.board_theme or config.board_theme
        colors = Styles.get_board_colors(theme_name)
        file_idx = chess.square_file(square)
        rank_idx = chess.square_rank(square)
        is_light = (file_idx + rank_idx) % 2 == 1
        square_hex = colors["light"] if is_light else colors["dark"]
        sq_color = QColor(square_hex)
        # Dark square → white dot; light square → black dot for maximum contrast.
        if sq_color.lightness() < 128:
            return Styles.COLOR_MOVE_DOT_ON_DARK
        return Styles.COLOR_MOVE_DOT_ON_LIGHT

    # ------------------------------------------------------------------ Historic / Free Position
    def load_fen(self, fen: str, flipped: bool | None = None, *, chess960: bool | None = None):
        """Load a position for free play.

        ``flipped`` and ``chess960`` are tri-state: pass a value to override the
        caller's policy, omit it to keep the current orientation. Omitting
        ``chess960`` resets to standard chess, preserving the historic-analysis
        contract; live exploration always passes it explicitly.
        """
        if flipped is not None:
            self.is_flipped = flipped
        self.is_chess960 = bool(chess960) if chess960 is not None else False
        self.board = chess.Board(fen, chess960=self.is_chess960)
        self.interactive = True
        self.dimmed = False
        self.best_move_uci = None
        self.last_move_classification = None
        self.last_move_uci = None
        self.game_moves = []
        self.current_move_index = -1
        self.selected_square = None
        self.legal_destinations = []
        self.drag_start_sq = None
        self.drag_start_pos = None
        self.is_dragging = False
        self.drag_piece_label.hide()
        self.update_board(animate=True)
        self.draw_interactive_overlays()

    # ------------------------------------------------------------------ Game Playback
    def load_game(self, game_analysis):
        self.interactive = False
        self.dimmed = False
        self.best_move_uci = None
        self.last_move_classification = None
        self.last_move_uci = None
        # Never inherit the orientation of a historic/free-play FEN.
        self.is_flipped = False
        self.selected_square = None
        self.legal_destinations = []
        self.drag_piece_label.hide()
        self.is_dragging = False
        self.drag_start_pos = None
        self.is_chess960 = game_analysis.metadata.chess960
        self.board = chess.Board(chess960=self.is_chess960)
        self.game_moves = game_analysis.moves
        self.current_move_index = -1
        self.update_board(animate=True)
        self.draw_overlays(-1)
        self.eval_bar.set_eval(0, None)

    def set_position(self, move_index):
        """
        Sets the board to the position AFTER the move at move_index.
        If move_index is -1, set to initial position.
        """
        self.current_move_index = move_index
        cp = 0.0
        mate = None
        moving_pieces: list[tuple[int, int, chess.Piece]] = []

        if self.game_moves and move_index >= 0:
            idx = min(move_index, len(self.game_moves) - 1)
            move = self.game_moves[idx]
            chess_move = chess.Move.from_uci(move.uci)
            # fen_before is cached on every MoveAnalysis, so rebuilding the
            # board from move 0 on every navigation step is unnecessary.
            self.board = chess.Board(move.fen_before, chess960=self.is_chess960)
            moving_pieces = self._moving_pieces(chess_move)
            self.board.push_uci(move.uci)
            if move_index == idx:
                if move.eval_after_mate is not None:
                    mate = move.eval_after_mate
                elif move.eval_after_cp is not None:
                    cp = move.eval_after_cp
        else:
            start_fen = self.game_moves[0].fen_before if self.game_moves else None
            self.board = (
                chess.Board(start_fen, chess960=self.is_chess960)
                if start_fen
                else chess.Board(chess960=self.is_chess960)
            )
            self.last_move_uci = None

        if moving_pieces:
            self.update_board()
        else:
            self.update_board(animate=True)
        self.draw_overlays(move_index)
        self.eval_bar.set_eval(cp, mate)
        self._start_piece_transition(moving_pieces)

    def set_board(self, board: chess.Board):
        """Swap in an externally maintained board, clearing interaction state with it."""
        self.board = board
        self.is_chess960 = board.chess960
        self.selected_square = None
        self.legal_destinations = []
        self.best_move_uci = None
        self.last_move_classification = None
        self.last_move_uci = None
        self.update_board(animate=True)
        self.draw_interactive_overlays()

    # ------------------------------------------------------------------ Analysis / Variation
    def load_analysis_position(
        self, fen: str, chess960: bool = False, last_move_uci: str | None = None
    ):
        """
        Load a position for free analysis while keeping the game replay data.

        Unlike ``load_fen`` this never clears ``game_moves``, so leaving the
        analysis position can restore the game with ``set_position``.

        ``last_move_uci`` highlights the move that led to this position, since
        the board is constructed from a FEN and has no move-stack history.
        """
        self.board = chess.Board(fen, chess960=chess960)
        self.is_chess960 = chess960
        self.interactive = True
        self.last_move_classification = None
        self.last_move_uci = last_move_uci
        self.selected_square = None
        self.legal_destinations = []
        self.drag_start_sq = None
        self.drag_start_pos = None
        self.is_dragging = False
        self.drag_piece_label.hide()
        self.update_board(animate=True)
        self.draw_interactive_overlays()

    def set_interactive(self, enabled: bool):
        self.interactive = enabled

    def set_show_legal_moves(self, enabled: bool):
        self.show_legal_moves = enabled
        self.draw_interactive_overlays()

    def set_best_move(self, uci: str | None):
        """Draw the engine's top move as an arrow over the board."""
        if uci == self.best_move_uci:
            return
        self.best_move_uci = uci
        self.update_board()

    def set_last_move_classification(self, classification: str | None):
        """Show (or clear) the badge for the move just played."""
        self.last_move_classification = classification
        if self.config.classification_overlay == "last_move":
            self.draw_interactive_overlays()

    def set_dimmed(self, dimmed: bool):
        """Visually mark the board as an analysis/variation surface."""
        if self.dimmed == dimmed:
            return
        self.dimmed = dimmed
        self.update_board()
        if dimmed:
            # The game-move classification badges belong to the replayed game,
            # not to the free-analysis position; drop them when entering it.
            self.draw_interactive_overlays()

    def undo_move(self) -> bool:
        """Pop the last move from the board (used by variation exploration)."""
        if not self.board.move_stack:
            return False
        move = self.board.move_stack[-1]
        self.board.pop()
        self.selected_square = None
        self.legal_destinations = []
        moving_pieces = self._moving_pieces(move)
        self.update_board()
        self.draw_interactive_overlays()
        self._start_piece_transition(moving_pieces)
        return True

    def flip_board(self):
        self.is_flipped = not self.is_flipped
        self.update_board()
        if self.interactive:
            self.draw_interactive_overlays()
        else:
            self.draw_overlays(self.current_move_index)

    def draw_overlays(self, move_index):
        # Clear existing overlays
        self._clear_overlays()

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

            # Ensure grid is 8x8
            for r in range(8):
                self.overlay_layout.setRowStretch(r, 1)
            for c in range(8):
                self.overlay_layout.setColumnStretch(c, 1)

            self.overlay_layout.addWidget(
                lbl, row, col, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight
            )
        except Exception as e:
            logger.debug(f"Error drawing overlay: {e}")

    def _resolve_display_preferences(self):
        """Resolve appearance prefs: a page override wins, otherwise the user setting."""
        from src.utils.config import ConfigManager

        prefs = ConfigManager()

        def resolve(override: bool | None, key: str, default: bool = True) -> bool:
            return bool(override) if override is not None else bool(prefs.get(key, default))

        self._show_coordinates = resolve(
            self.config.show_coordinates, "board_show_coordinates"
        )
        self._show_classification = resolve(
            self.config.show_classification_overlay, "board_show_classification"
        )
        self._show_last_move = resolve(
            self.config.show_last_move, "board_show_last_move"
        )
        self._show_best_move_arrow = resolve(
            self.config.show_best_move_arrow, "board_show_best_move_arrow"
        )
        self._show_eval_bar = resolve(
            self.config.show_eval_bar, "board_show_eval_bar"
        )
        # Page opt-in (BoardConfig) AND the live user preference.
        self._wheel_navigation = bool(self.config.wheel_navigation) and resolve(
            None, "board_wheel_navigation", True
        )

    def set_eval_bar_visible(self, visible: bool) -> None:
        """Tell the board whether its host currently has a position worth showing."""
        self._eval_bar_host_visible = bool(visible)
        self._apply_eval_bar_visibility()

    def _apply_eval_bar_visibility(self) -> None:
        if hasattr(self, "eval_bar"):
            self.eval_bar.setVisible(self._eval_bar_host_visible and self._show_eval_bar)

    def refresh_settings(self):
        """Re-read appearance settings and redraw, clearing any now-hidden overlay."""
        self.update_board()
        # The eval bar paints from theme tokens rather than QSS; repaint it
        # explicitly so a theme switch does not keep the previous colours.
        self.eval_bar.update()
        if self.interactive:
            self.draw_interactive_overlays()
        else:
            self.draw_overlays(self.current_move_index)

    def _clear_piece_transition(self) -> None:
        group = self._piece_transition_group
        self._piece_transition_group = None
        labels, self._piece_transition_labels = self._piece_transition_labels, []
        masks, self._piece_transition_masks = self._piece_transition_masks, []
        if group is not None:
            try:
                group.stop()
                group.deleteLater()
            except RuntimeError:
                pass
        for widget in (*labels, *masks):
            try:
                widget.hide()
                widget.deleteLater()
            except RuntimeError:
                pass

    def _clear_board_transition(self) -> None:
        """Remove the snapshot cross-fade and cancel its animation."""
        self._board_transition_token += 1
        animation = self._board_transition_animation
        self._board_transition_animation = None
        effect = self._board_transition_effect
        self._board_transition_effect = None
        overlay = self._board_transition_overlay
        self._board_transition_overlay = None
        if animation is not None:
            try:
                animation.stop()
                animation.deleteLater()
            except RuntimeError:
                pass
        if effect is not None:
            Motion.stop(effect, b"opacity")
        if overlay is not None:
            try:
                overlay.hide()
                overlay.deleteLater()
            except RuntimeError:
                pass
        self._clear_piece_transition()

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

    @staticmethod
    def _piece_pixmap(piece: chess.Piece, size: int) -> QPixmap:
        from src.gui.board.piece_themes import (
            _load_theme_cached,
            get_current_theme_name,
        )

        pieces = _load_theme_cached(get_current_theme_name())
        g_content = pieces.get(piece.symbol(), "")
        if not g_content:
            return QPixmap()
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45">'
            f"{g_content}</svg>"
        )
        renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
        pixel_size = max(1, int(round(size * 2)))
        pixmap = QPixmap(pixel_size, pixel_size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        try:
            renderer.render(painter)
        finally:
            painter.end()
        pixmap.setDevicePixelRatio(2.0)
        return pixmap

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

            mask = QWidget(self.board_container)
            mask.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            mask.setAutoFillBackground(True)
            palette = mask.palette()
            palette.setColor(
                QPalette.ColorRole.Window,
                QColor(self._square_color(to_sq)),
            )
            mask.setPalette(palette)
            mask.setGeometry(destination)
            mask.show()
            mask.raise_()
            masks.append(mask)

            pixmap = self._piece_pixmap(piece, source.width())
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

    def update_board(self, *, animate: bool = False):
        if animate:
            self._start_board_transition()
        else:
            self._clear_board_transition()
        # Determine colors from configured theme
        from src.gui.board.piece_themes import get_piece_defs
        from src.utils.config import ConfigManager

        self._resolve_display_preferences()
        self._apply_eval_bar_visibility()
        config = ConfigManager()
        board_theme_name = self.config.board_theme or config.board_theme
        piece_theme_name = self.config.piece_theme or config.piece_theme
        colors = Styles.get_board_colors(board_theme_name)

        # Get the piece definitions for the selected theme.
        piece_defs = get_piece_defs(piece_theme_name)

        # Generate custom SVG with our piece definitions
        svg_data = self._generate_custom_board_svg(colors, piece_defs)
        try:
            self.svg_widget.load(svg_data)
        except RuntimeError:
            pass

    def _generate_custom_board_svg(self, colors, piece_defs):
        """
        Generate a custom SVG board with the given colors and piece definitions.
        """
        SQUARE_SIZE = 45
        MARGIN = 15
        BOARD_SIZE = 8 * SQUARE_SIZE
        FULL_SIZE = BOARD_SIZE + 2 * MARGIN

        orientation = not self.is_flipped  # True = white at bottom

        # Resolve last move to highlight
        last_move = None
        if self._show_last_move:
            if self.board.move_stack:
                last_move = self.board.move_stack[-1]
            elif getattr(self, "last_move_uci", None):
                try:
                    last_move = chess.Move.from_uci(self.last_move_uci)
                except ValueError:
                    last_move = None
        last_from = last_move.from_square if last_move else None
        last_to = last_move.to_square if last_move else None

        # Create SVG root
        svg = ET.Element(
            "svg",
            {
                "xmlns": "http://www.w3.org/2000/svg",
                "xmlns:xlink": "http://www.w3.org/1999/xlink",
                "viewBox": f"0 0 {FULL_SIZE} {FULL_SIZE}",
                "width": str(FULL_SIZE),
                "height": str(FULL_SIZE),
            },
        )

        # Background
        ET.SubElement(
            svg,
            "rect",
            {
                "x": "0",
                "y": "0",
                "width": str(FULL_SIZE),
                "height": str(FULL_SIZE),
                "fill": Styles.COLOR_BACKGROUND,
            },
        )

        defs = ET.SubElement(svg, "defs")
        wrapped = f'<root xmlns="http://www.w3.org/2000/svg">{piece_defs}</root>'
        try:
            wrapper_root = safe_fromstring(wrapped)
            for piece_elem in wrapper_root:
                defs.append(piece_elem)
        except ET.ParseError as e:
            logger.warning(f"Error parsing piece defs: {e}")

        # Draw squares
        for square in chess.SQUARES:
            file_idx = chess.square_file(square)
            rank_idx = chess.square_rank(square)

            if orientation:
                x = MARGIN + file_idx * SQUARE_SIZE
                y = MARGIN + (7 - rank_idx) * SQUARE_SIZE
            else:
                x = MARGIN + (7 - file_idx) * SQUARE_SIZE
                y = MARGIN + rank_idx * SQUARE_SIZE

            is_light = (file_idx + rank_idx) % 2 == 1
            fill_color = colors["light"] if is_light else colors["dark"]

            add_svg_rect(svg, x, y, SQUARE_SIZE, SQUARE_SIZE, fill_color)

            # Highlight last move squares
            if last_move and square in (last_from, last_to):
                add_svg_rect(
                    svg,
                    x,
                    y,
                    SQUARE_SIZE,
                    SQUARE_SIZE,
                    Styles.COLOR_BOARD_HIGHLIGHT,
                    opacity="0.35",
                )

        # Draw coordinates
        if self._show_coordinates:
            coord_style = (
                f"font-size:10px;fill:{Styles.COLOR_TEXT_SECONDARY};font-family:sans-serif"
            )

            for i in range(8):
                file_letter = chess.FILE_NAMES[i if orientation else 7 - i]
                file_x = MARGIN + i * SQUARE_SIZE + SQUARE_SIZE // 2 - 3
                ET.SubElement(
                    svg,
                    "text",
                    {"x": str(file_x), "y": str(FULL_SIZE - 3), "style": coord_style},
                ).text = file_letter

                rank_number = str(8 - i if orientation else i + 1)
                rank_y = MARGIN + i * SQUARE_SIZE + SQUARE_SIZE // 2 + 4
                ET.SubElement(
                    svg, "text", {"x": "3", "y": str(rank_y), "style": coord_style}
                ).text = rank_number

        # Draw pieces
        for square in chess.SQUARES:
            piece = self.board.piece_at(square)
            if piece:
                file_idx = chess.square_file(square)
                rank_idx = chess.square_rank(square)

                if orientation:
                    x = MARGIN + file_idx * SQUARE_SIZE
                    y = MARGIN + (7 - rank_idx) * SQUARE_SIZE
                else:
                    x = MARGIN + (7 - file_idx) * SQUARE_SIZE
                    y = MARGIN + rank_idx * SQUARE_SIZE

                color_name = "white" if piece.color else "black"
                piece_type_name = chess.PIECE_NAMES[piece.piece_type]
                add_svg_use(svg, f"#{color_name}-{piece_type_name}", x, y)

        # Analysis mode: wash the board out slightly, then keep the arrow vivid
        # on top so the suggested move still reads at a glance.
        if self.dimmed:
            ET.SubElement(
                svg,
                "rect",
                {
                    "x": str(MARGIN),
                    "y": str(MARGIN),
                    "width": str(BOARD_SIZE),
                    "height": str(BOARD_SIZE),
                    "fill": Styles.COLOR_BOARD_DIM,
                    "opacity": "0.10",
                },
            )

        if self.best_move_uci and self._show_best_move_arrow:
            self._draw_best_move_arrow(svg, MARGIN, SQUARE_SIZE)

        return ET.tostring(svg, encoding="utf-8")

    def _draw_best_move_arrow(self, svg_root, margin: int, square_size: int):
        """Append the best-move arrow for the current orientation."""
        try:
            from_sq = chess.parse_square(self.best_move_uci[:2])
            to_sq = chess.parse_square(self.best_move_uci[2:4])
        except ValueError:
            logger.warning("Invalid best-move UCI: %s", self.best_move_uci)
            return

        def center(square):
            file_idx = chess.square_file(square)
            rank_idx = chess.square_rank(square)
            if not self.is_flipped:
                return (
                    margin + file_idx * square_size + square_size / 2,
                    margin + (7 - rank_idx) * square_size + square_size / 2,
                )
            return (
                margin + (7 - file_idx) * square_size + square_size / 2,
                margin + rank_idx * square_size + square_size / 2,
            )

        x1, y1 = center(from_sq)
        x2, y2 = center(to_sq)
        self._add_arrow(
            svg_root, x1, y1, x2, y2, color=Styles.COLOR_ACCENT, opacity="0.4", width=14
        )

    def _add_arrow(self, svg_root, x1, y1, x2, y2, color=None, opacity="0.4", width=14):
        """Append an SVG arrow to the root element."""
        color = color or Styles.COLOR_ACCENT
        dx = x2 - x1
        dy = y2 - y1
        length = math.sqrt(dx * dx + dy * dy)
        if length < 1:
            return

        # Shorten tail and head slightly so it doesn't cover pieces entirely
        shorten_tail = width * 0.8
        shorten_head = width * 1.8
        ux = dx / length
        uy = dy / length

        sx = x1 + ux * shorten_tail
        sy = y1 + uy * shorten_tail
        ex = x2 - ux * shorten_head
        ey = y2 - uy * shorten_head

        # Arrow head (triangle) - wider and proportional
        arrow_width = width * 1.8
        px = -uy * arrow_width
        py = ux * arrow_width

        points = (
            f"{x2 - ux*width*0.5},{y2 - uy*width*0.5} "
            f"{ex + px},{ey + py} "
            f"{ex - px},{ey - py}"
        )

        ET.SubElement(
            svg_root,
            "line",
            {
                "x1": str(sx),
                "y1": str(sy),
                "x2": str(ex),
                "y2": str(ey),
                "stroke": color,
                "stroke-width": str(width),
                "stroke-linecap": "butt",
                "opacity": opacity,
            },
        )
        ET.SubElement(
            svg_root,
            "polygon",
            {"points": points, "fill": color, "opacity": opacity},
        )
