# SPDX-License-Identifier: GPL-3.0-only
"""Interactive chess Position Editor reusing the shared Board widget."""

from __future__ import annotations

import chess
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.backend.play import (
    clear_board,
    set_piece_at,
    validate_fen,
    validate_position,
)
from src.gui.board.board import Board, BoardConfig
from src.gui.board.canvas import cached_piece_pixmap
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    Checkbox,
    CheckboxVariant,
    ElidedLabel,
    IconLabel,
    Input,
    Label,
    SegmentedControl,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.gui.styles import Styles
from src.i18n import tr

_PIECE_BUTTONS: tuple[tuple[str, str], ...] = (
    ("K", "White King"),
    ("Q", "White Queen"),
    ("R", "White Rook"),
    ("B", "White Bishop"),
    ("N", "White Knight"),
    ("P", "White Pawn"),
    ("k", "Black King"),
    ("q", "Black Queen"),
    ("r", "Black Rook"),
    ("b", "Black Bishop"),
    ("n", "Black Knight"),
    ("p", "Black Pawn"),
)


class PositionEditorPanel(QWidget):
    """Build and validate a custom chess position before playing Stockfish."""

    apply_requested = pyqtSignal(str, bool)  # fen, chess960
    back_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._board_state = chess.Board()
        self._chess960 = False
        self._active_brush: str | None = "Q"  # piece symbol or None for erase
        self._brush_buttons: dict[str | None, Card | Button] = {}
        self._piece_icons: dict[str, IconLabel] = {}
        self._syncing_fen = False
        self._is_current_valid = True

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 8, 20, 8)
        header_layout.setSpacing(12)

        header_layout.addWidget(
            Label(tr("play.editor.title"), role=TextRole.SUBHEADING, weight=700)
        )
        header_layout.addWidget(
            ElidedLabel(
                tr("play.editor.subtitle"),
                role=TextRole.BODY,
                tone=TextTone.SECONDARY,
            ),
            1,
        )
        header_layout.addWidget(
            Button(
                tr("play.setup.back"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.SM,
                on_click=self.back_requested.emit,
            )
        )
        outer.addWidget(header_bar)

        body = QHBoxLayout()
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(20)

        # Left: expanding editable Board hero
        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(6)

        self.board = Board(
            BoardConfig(
                interactive=True,
                drag_and_drop=False,
                click_to_move=False,
                show_legal_moves=False,
                show_eval_bar=False,
                show_best_move_arrow=False,
            )
        )
        self.board.set_editor_mode(True)
        self.board.setMinimumSize(360, 360)
        self.board.square_clicked.connect(self._on_square_clicked)
        left_col.addWidget(self.board, 1)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(8, 0, 8, 0)
        self._validation_badge = StatusBadge(
            tr("play.editor.valid"), tone="engine_ready", size=BadgeSize.SM
        )
        self._error_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        self._error_label.hide()
        status_row.addWidget(self._validation_badge, 0)
        status_row.addWidget(self._error_label, 1)
        status_row.addStretch(1)
        left_col.addLayout(status_row)

        body.addLayout(left_col, 1)

        # Right: compact inspector panel
        right_wrap = QWidget()
        right_wrap.setMinimumWidth(360)
        right_wrap.setMaximumWidth(420)
        right_layout = QVBoxLayout(right_wrap)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        Styles.apply_transparent(scroll)

        ctrl_card = Card(size=CardSize.LG)
        cl = ctrl_card.body_layout
        cl.setSpacing(18)

        palette_group = QVBoxLayout()
        palette_group.setSpacing(6)
        palette_group.addWidget(
            Label(tr("play.editor.palette"), role=TextRole.CAPTION, weight=600)
        )
        palette = QGridLayout()
        palette.setSpacing(6)
        piece_theme = self.board._render_piece_theme
        for idx, (sym, label_name) in enumerate(_PIECE_BUTTONS):
            pixmap = cached_piece_pixmap(piece_theme, sym, 34, dpr=2.0)
            tile = Card(
                size=CardSize.SM,
                clickable=True,
                hoverable=True,
            )
            tile.setFixedSize(52, 52)
            tile.setToolTip(label_name)
            tile.setAccessibleName(label_name)
            tile.layout().setContentsMargins(4, 4, 4, 4)
            tile.body_layout.setContentsMargins(0, 0, 0, 0)
            icon_lbl = IconLabel(pixmap, size=34)
            tile.body_layout.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignCenter)
            tile.clicked.connect(lambda s=sym: self._select_brush(s))
            self._piece_icons[sym] = icon_lbl
            self._brush_buttons[sym] = tile
            palette.addWidget(tile, idx // 6, idx % 6)
        erase_btn = Button(
            tr("play.editor.erase"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=lambda _=False: self._select_brush(None),
        )
        erase_btn.setCheckable(True)
        self._brush_buttons[None] = erase_btn
        palette.addWidget(erase_btn, 2, 0, 1, 2)
        palette_group.addLayout(palette)
        cl.addLayout(palette_group)

        turn_group = QVBoxLayout()
        turn_group.setSpacing(6)
        turn_group.addWidget(
            Label(tr("play.editor.turn"), role=TextRole.CAPTION, weight=600)
        )
        self.turn_control = SegmentedControl(
            [
                (tr("play.setup.color.white"), "white"),
                (tr("play.setup.color.black"), "black"),
            ],
            value="white",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.turn_control.valueChanged.connect(self._on_turn_changed)
        turn_group.addWidget(self.turn_control)
        cl.addLayout(turn_group)

        castle_group = QVBoxLayout()
        castle_group.setSpacing(6)
        castle_group.addWidget(
            Label(tr("play.editor.castling"), role=TextRole.CAPTION, weight=600)
        )
        castle_grid = QGridLayout()
        castle_grid.setHorizontalSpacing(14)
        castle_grid.setVerticalSpacing(8)
        self._castle_checks: dict[str, Checkbox] = {}
        castle_rows = (
            (tr("play.setup.color.white"), ("K", "Q"), 0),
            (tr("play.setup.color.black"), ("k", "q"), 1),
        )
        for side_label, (k_flag, q_flag), row in castle_rows:
            castle_grid.addWidget(
                Label(side_label, role=TextRole.CAPTION, tone=TextTone.SECONDARY),
                row,
                0,
            )
            for col, (flag, text) in enumerate(((k_flag, "O-O"), (q_flag, "O-O-O")), start=1):
                chk = Checkbox(text, variant=CheckboxVariant.COMPACT)
                chk.toggled.connect(self._on_castling_changed)
                self._castle_checks[flag] = chk
                castle_grid.addWidget(chk, row, col)
        castle_grid.setColumnStretch(3, 1)
        castle_group.addLayout(castle_grid)
        cl.addLayout(castle_group)

        fen_group = QVBoxLayout()
        fen_group.setSpacing(6)
        fen_group.addWidget(
            Label(tr("play.editor.fen"), role=TextRole.CAPTION, weight=600)
        )
        self.fen_input = Input(on_change=self._on_fen_edited)
        self.fen_input.setAccessibleName(tr("play.editor.fen"))
        fen_group.addWidget(self.fen_input)

        quick = QHBoxLayout()
        quick.setSpacing(8)
        quick.addWidget(
            Button(
                tr("play.editor.initial"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.SM,
                full_width=True,
                on_click=self._set_initial,
            ),
            1,
        )
        quick.addWidget(
            Button(
                tr("play.editor.clear"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.SM,
                full_width=True,
                on_click=self._clear_all,
            ),
            1,
        )
        quick.addWidget(
            Button(
                tr("play.game.action.flip"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.SM,
                full_width=True,
                on_click=self._flip,
            ),
            1,
        )
        fen_group.addLayout(quick)
        cl.addLayout(fen_group)

        cl.addStretch(1)
        scroll.setWidget(ctrl_card)
        right_layout.addWidget(scroll, 1)

        self.btn_apply = Button(
            tr("play.editor.use_position"),
            variant=ButtonVariant.PRIMARY,
            size=ButtonSize.LG,
            full_width=True,
            on_click=self._emit_apply,
        )
        right_layout.addWidget(self.btn_apply)

        body.addWidget(right_wrap, 0)
        outer.addLayout(body, 1)

        self._select_brush("Q")
        self.load_fen(chess.STARTING_FEN, chess960=False)

    def load_fen(self, fen: str, *, chess960: bool = False) -> None:
        self._chess960 = bool(chess960)
        self._refresh_palette_icons()
        board, _validation = validate_fen(fen, chess960=self._chess960)
        self._board_state = board if board is not None else chess.Board(chess960=self._chess960)
        self._sync_from_board()

    def _refresh_palette_icons(self) -> None:
        piece_theme = self.board._render_piece_theme
        for sym, _label_name in _PIECE_BUTTONS:
            icon_lbl = self._piece_icons.get(sym)
            if icon_lbl is not None:
                pixmap = cached_piece_pixmap(piece_theme, sym, 34, dpr=2.0)
                icon_lbl.set_icon(pixmap)

    def _select_brush(self, symbol: str | None) -> None:
        self._active_brush = symbol
        for key, widget in self._brush_buttons.items():
            if isinstance(widget, Card):
                widget.set_selected(key == symbol, emit=False)
            else:
                widget.setChecked(key == symbol)

    def _on_square_clicked(self, square: int) -> None:
        piece = chess.Piece.from_symbol(self._active_brush) if self._active_brush else None
        self._board_state = set_piece_at(self._board_state, square, piece)
        self._sync_from_board()

    def _on_turn_changed(self, value: str) -> None:
        self._board_state.turn = chess.WHITE if value == "white" else chess.BLACK
        self._sync_from_board()

    def _on_castling_changed(self, _checked: bool) -> None:
        if self._syncing_fen:
            return
        fen_rights = "".join(
            flag for flag, chk in self._castle_checks.items() if chk.isChecked()
        )
        updated = self._board_state.copy(stack=False)
        try:
            updated.set_castling_fen(fen_rights or "-")
            updated.castling_rights = updated.clean_castling_rights()
            self._board_state = updated
        except ValueError:
            pass
        self._sync_from_board()

    def _on_fen_edited(self, text: str) -> None:
        if self._syncing_fen:
            return
        board, validation = validate_fen(text, chess960=self._chess960)
        if board is not None:
            self._board_state = board
            self._syncing_fen = True
            try:
                self.board.board = board.copy(stack=False)
                self.board.last_move = None
                self.board.svg_widget.update()
                self.turn_control.set_value(
                    "white" if board.turn is chess.WHITE else "black",
                    emit=False,
                )
                castling = board.castling_xfen()
                for flag, chk in self._castle_checks.items():
                    chk.setChecked(flag in castling)
                self._update_castling_enabled(board)
            finally:
                self._syncing_fen = False
        self._apply_validation(validation)

    def _update_castling_enabled(self, board: chess.Board) -> None:
        """Disable castling checkboxes when the king/rook is not in a castling square."""
        if board.chess960:
            for chk in self._castle_checks.values():
                chk.setEnabled(True)
            return
        probe = board.copy(stack=False)
        probe.set_castling_fen("KQkq")
        possible = probe.clean_castling_rights()
        mapping = (
            ("K", chess.BB_H1),
            ("Q", chess.BB_A1),
            ("k", chess.BB_H8),
            ("q", chess.BB_A8),
        )
        for flag, rook_bb in mapping:
            chk = self._castle_checks.get(flag)
            if chk is not None:
                chk.setEnabled(bool(possible & rook_bb))

    def _set_initial(self) -> None:
        self._board_state = chess.Board(chess960=self._chess960)
        self._sync_from_board()

    def _clear_all(self) -> None:
        self._board_state = clear_board(chess960=self._chess960)
        self._sync_from_board()

    def _flip(self) -> None:
        self.board.is_flipped = not self.board.is_flipped
        self.board.svg_widget.update()

    def _sync_from_board(self) -> None:
        self._syncing_fen = True
        try:
            self.board.board = self._board_state.copy(stack=False)
            self.board.last_move = None
            self.board.svg_widget.update()
            self.turn_control.set_value(
                "white" if self._board_state.turn is chess.WHITE else "black",
                emit=False,
            )
            castling = self._board_state.castling_xfen()
            for flag, chk in self._castle_checks.items():
                chk.setChecked(flag in castling)
            self._update_castling_enabled(self._board_state)
            self.fen_input.setText(self._board_state.fen())
            self.fen_input.setCursorPosition(0)
            self._apply_validation(validate_position(self._board_state))
        finally:
            self._syncing_fen = False

    def _apply_validation(self, validation) -> None:
        self._is_current_valid = bool(validation.is_valid)
        self.btn_apply.setEnabled(self._is_current_valid)
        if self._is_current_valid:
            self._validation_badge.setText(tr("play.editor.valid"))
            self._error_label.hide()
        else:
            self._validation_badge.setText(tr("play.editor.invalid"))
            self._error_label.setText(" ".join(validation.errors))
            self._error_label.show()

    def _emit_apply(self) -> None:
        if self._is_current_valid and validate_position(self._board_state).is_valid:
            self.apply_requested.emit(self._board_state.fen(), self._chess960)
