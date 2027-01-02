"""The single chess board widget used by every page.

Page differences — interactivity, overlays, eval bar, themes — are expressed with
:class:`BoardConfig`. Pages instantiate ``Board`` with a config and connect its
signals; they never subclass it or re-implement its interaction handling.
"""

from dataclasses import dataclass
from typing import Literal

import chess
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QGraphicsOpacityEffect,
    QGridLayout,
    QSizePolicy,
    QWidget,
)

from src.gui.board.canvas import BoardCanvasWidget
from src.gui.board.eval_bar import EvalBarWidget
from src.gui.board.interaction import BoardInteractionMixin
from src.gui.board.overlays import BoardOverlaysMixin
from src.gui.board.transitions import BoardTransitionsMixin
from src.gui.components import IconLabel
from src.gui.styles import Styles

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
    board_texture: str | None = None
    board_texture_strength: int | None = None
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


class Board(
    BoardInteractionMixin,
    BoardOverlaysMixin,
    BoardTransitionsMixin,
    QWidget,
):
    """Interactive chess board with playback, annotation and free-play modes."""

    move_made = pyqtSignal(str)  # Emits board FEN after any move is played
    # Sound event name for a user-driven move or a rejected attempt. Replayed
    # positions (explorer resync, navigation) push directly and never emit.
    sound_event = pyqtSignal(str)
    board_side_changed = pyqtSignal(int)  # Emits the rendered square board size
    wheel_navigate = pyqtSignal(int)  # -1 previous move, +1 next move
    square_clicked = pyqtSignal(int)  # Emitted in editor_mode without moving pieces
    premove_requested = pyqtSignal(int, int)  # from_sq, to_sq during opponent turn
    premove_cleared = pyqtSignal()

    def __init__(self, config: BoardConfig | None = None, parent=None):
        super().__init__(parent)
        self.config = config or BoardConfig()

        self.board = chess.Board(chess960=self.config.chess960)
        self.is_flipped = False  # False = White bottom, True = Black bottom
        self.is_chess960 = self.config.chess960
        self._last_board_side = 0
        self._editor_mode = False
        self._premove_mode = False
        self._premove_color: chess.Color | None = None
        self._premove_squares: tuple[int, int] | None = None
        self._premove_color_attr: str = "COLOR_BLUNDER"
        self._premove_selected_sq: int | None = None

        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._drag_hidden_sq: int | None = None
        self._render_board_colors: dict[str, str] = Styles.get_board_colors(
            self.config.board_theme
        )
        self._render_board_texture: str = self.config.board_texture or "Plain"
        self._render_board_texture_strength: int = (
            self.config.board_texture_strength
            if self.config.board_texture_strength is not None
            else 35
        )
        self._render_piece_theme: str = "Standard"
        self.svg_widget = BoardCanvasWidget(self)

        self.eval_bar = EvalBarWidget()
        self.eval_bar.setParent(self)

        # Board Container (Stack Layout for Overlays)
        self.board_container = QWidget(self)
        self.board_layout = QGridLayout(self.board_container)
        self.board_layout.setContentsMargins(0, 0, 0, 0)
        self.board_layout.setSpacing(0)

        # Canvas Widget (Layer 0)
        self.board_layout.addWidget(self.svg_widget, 0, 0)
        self.board_layout.setRowStretch(0, 1)
        self.board_layout.setColumnStretch(0, 1)

        # Overlay Widget (Layer 1)
        self.overlay_widget = QWidget()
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
        self.last_move_uci = None

        # Resolved from BoardConfig + global appearance settings in update_board().
        self._show_coordinates = True
        self._show_classification = True
        self._show_last_move = True
        self._show_best_move_arrow = True
        self._show_eval_bar = True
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

        # Snapshot overlay used for short cross-fade / piece transitions.
        self._board_transition_overlay: IconLabel | None = None
        self._board_transition_effect: QGraphicsOpacityEffect | None = None
        self._board_transition_animation = None
        self._board_transition_token = 0
        self._piece_transition_group = None
        self._piece_transition_labels: list[IconLabel] = []
        self._piece_transition_masks: list[QWidget] = []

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

    # ------------------------------------------------------------------ Historic / Free Position
    def load_fen(self, fen: str, flipped: bool | None = None, *, chess960: bool | None = None):
        """Load a position for free play."""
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
        """Set the board to the position AFTER the move at ``move_index``."""
        previous_index = self.current_move_index
        self.current_move_index = move_index
        cp = 0.0
        mate = None
        moving_pieces: list[tuple[int, int, chess.Piece]] = []
        forward_step = (
            bool(self.game_moves)
            and move_index == previous_index + 1
            and 0 <= move_index < len(self.game_moves)
        )
        backward_step = (
            bool(self.game_moves)
            and move_index == previous_index - 1
            and 0 <= previous_index < len(self.game_moves)
        )

        if self.game_moves and move_index >= 0:
            idx = min(move_index, len(self.game_moves) - 1)
            move = self.game_moves[idx]
            chess_move = chess.Move.from_uci(move.uci)
            self.board = chess.Board(move.fen_before, chess960=self.is_chess960)
            if forward_step:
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

        if backward_step:
            undone_move = chess.Move.from_uci(self.game_moves[previous_index].uci)
            moving_pieces = [
                (to_sq, from_sq, piece)
                for from_sq, to_sq, piece in self._moving_pieces(undone_move)
            ]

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
        """Load a position for free analysis while keeping the game replay data."""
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

    def set_editor_mode(self, enabled: bool) -> None:
        """Route board clicks to ``square_clicked`` for position editing."""
        self._editor_mode = bool(enabled)
        if enabled:
            self.selected_square = None
            self.legal_destinations = []
            self.draw_interactive_overlays()

    def set_premove_mode(
        self, enabled: bool, color: chess.Color | None = None
    ) -> None:
        """Enable drag-or-click premoving for ``color`` during opponent turn."""
        self._premove_mode = bool(enabled)
        self._premove_color = color if enabled else None
        if not enabled:
            self._premove_selected_sq = None
            self.drag_start_pos = None
            if self.is_dragging:
                self.is_dragging = False
                self._drag_hidden_sq = None
                self.drag_piece_label.hide()

    def set_premove_squares(
        self,
        squares: tuple[int, int] | None,
        *,
        color_attr: str = "COLOR_BLUNDER",
    ) -> None:
        """Highlight origin/destination squares (defaults to blunder red for premoves)."""
        self._premove_squares = squares
        self._premove_color_attr = color_attr
        self._premove_selected_sq = None
        self.svg_widget.update()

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
            self.draw_interactive_overlays()

    def undo_move(self) -> bool:
        """Pop the last move from the board (used by variation exploration)."""
        if not self.board.move_stack:
            return False
        move = self.board.move_stack[-1]
        self.board.pop()
        self.selected_square = None
        self.legal_destinations = []
        moving_pieces = [
            (to_sq, from_sq, piece)
            for from_sq, to_sq, piece in self._moving_pieces(move)
        ]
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
        self.eval_bar.update()
        if self.interactive:
            self.draw_interactive_overlays()
        else:
            self.draw_overlays(self.current_move_index)

    def update_board(self, *, animate: bool = False):
        self._drag_hidden_sq = None
        if animate:
            self._start_board_transition()
        else:
            self._clear_board_transition()
        from src.utils.config import ConfigManager

        self._resolve_display_preferences()
        self._apply_eval_bar_visibility()
        config = ConfigManager()
        board_theme_name = self.config.board_theme or config.board_theme
        self._render_board_texture = self.config.board_texture or config.board_texture
        self._render_board_texture_strength = (
            self.config.board_texture_strength
            if self.config.board_texture_strength is not None
            else config.board_texture_strength
        )
        self._render_piece_theme = self.config.piece_theme or config.piece_theme
        self._render_board_colors = Styles.get_board_colors(board_theme_name)
        try:
            self.svg_widget.update()
        except RuntimeError:
            pass
