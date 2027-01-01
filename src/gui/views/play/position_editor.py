# SPDX-License-Identifier: GPL-3.0-only
"""Interactive chess Position Editor reusing the shared Board widget."""

from __future__ import annotations

import chess
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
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
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    Checkbox,
    Input,
    Label,
    SegmentedControl,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.i18n import tr

_PIECE_BUTTONS: tuple[tuple[str, str], ...] = (
    ("K", "♔"),
    ("Q", "♕"),
    ("R", "♖"),
    ("B", "♗"),
    ("N", "♘"),
    ("P", "♙"),
    ("k", "♚"),
    ("q", "♛"),
    ("r", "♜"),
    ("b", "♝"),
    ("n", "♞"),
    ("p", "♟"),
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
        self._brush_buttons: dict[str | None, Button] = {}
        self._syncing_fen = False

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        hdr.addWidget(Label(tr("play.editor.title"), role=TextRole.PAGE_TITLE))
        hdr.addWidget(
            Label(
                tr("play.editor.subtitle"),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
        )
        root.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(20)

        # Left: editable Board
        board_card = Card(size=CardSize.MD)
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
        self.board.setFixedSize(420, 420)
        self.board.square_clicked.connect(self._on_square_clicked)
        board_card.body_layout.addWidget(self.board)

        self._validation_badge = StatusBadge(
            tr("play.editor.valid"), tone="engine_ready", size=BadgeSize.SM
        )
        self._error_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        self._error_label.hide()
        board_card.body_layout.addWidget(self._validation_badge)
        board_card.body_layout.addWidget(self._error_label)
        body.addWidget(board_card, 0)

        # Right: palette & controls
        ctrl_card = Card(size=CardSize.LG)
        cl = ctrl_card.body_layout
        cl.setSpacing(14)

        cl.addWidget(Label(tr("play.editor.palette"), role=TextRole.BODY, weight=600))
        palette = QGridLayout()
        palette.setSpacing(6)
        for idx, (sym, glyph) in enumerate(_PIECE_BUTTONS):
            btn = Button(
                glyph,
                variant=ButtonVariant.GHOST,
                size=ButtonSize.SM,
                on_click=lambda _=False, s=sym: self._select_brush(s),
            )
            btn.setCheckable(True)
            self._brush_buttons[sym] = btn
            palette.addWidget(btn, idx // 6, idx % 6)
        erase_btn = Button(
            tr("play.editor.erase"),
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            on_click=lambda _=False: self._select_brush(None),
        )
        erase_btn.setCheckable(True)
        self._brush_buttons[None] = erase_btn
        palette.addWidget(erase_btn, 2, 0, 1, 2)
        cl.addLayout(palette)

        cl.addWidget(Label(tr("play.editor.turn"), role=TextRole.BODY, weight=600))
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
        cl.addWidget(self.turn_control)

        cl.addWidget(Label(tr("play.editor.castling"), role=TextRole.BODY, weight=600))
        castle_row = QHBoxLayout()
        self._castle_checks: dict[str, Checkbox] = {}
        for flag in ("K", "Q", "k", "q"):
            chk = Checkbox(flag)
            chk.toggled.connect(self._on_castling_changed)
            self._castle_checks[flag] = chk
            castle_row.addWidget(chk)
        castle_row.addStretch(1)
        cl.addLayout(castle_row)

        cl.addWidget(Label(tr("play.editor.fen"), role=TextRole.BODY, weight=600))
        self.fen_input = Input(on_change=self._on_fen_edited)
        self.fen_input.setAccessibleName(tr("play.editor.fen"))
        cl.addWidget(self.fen_input)

        quick = QHBoxLayout()
        quick.setSpacing(6)
        quick.addWidget(
            Button(
                tr("play.editor.initial"),
                variant=ButtonVariant.GHOST,
                size=ButtonSize.SM,
                on_click=self._set_initial,
            )
        )
        quick.addWidget(
            Button(
                tr("play.editor.clear"),
                variant=ButtonVariant.GHOST,
                size=ButtonSize.SM,
                on_click=self._clear_all,
            )
        )
        quick.addWidget(
            Button(
                tr("play.game.action.flip"),
                variant=ButtonVariant.GHOST,
                size=ButtonSize.SM,
                on_click=self._flip,
            )
        )
        quick.addStretch(1)
        cl.addLayout(quick)

        cl.addStretch(1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(
            Button(
                tr("play.setup.back"),
                variant=ButtonVariant.GHOST,
                size=ButtonSize.MD,
                on_click=self.back_requested.emit,
            )
        )
        self.btn_apply = Button(
            tr("play.editor.use_position"),
            variant=ButtonVariant.PRIMARY,
            size=ButtonSize.MD,
            on_click=self._emit_apply,
        )
        actions.addWidget(self.btn_apply)
        cl.addLayout(actions)

        body.addWidget(ctrl_card, 1)
        root.addLayout(body, 1)

        self._select_brush("Q")
        self.load_fen(chess.STARTING_FEN, chess960=False)

    def load_fen(self, fen: str, *, chess960: bool = False) -> None:
        self._chess960 = bool(chess960)
        board, _validation = validate_fen(fen, chess960=self._chess960)
        self._board_state = board if board is not None else chess.Board(chess960=self._chess960)
        self._sync_from_board()

    def _select_brush(self, symbol: str | None) -> None:
        self._active_brush = symbol
        for key, btn in self._brush_buttons.items():
            btn.setChecked(key == symbol)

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
            self.board.board = board.copy(stack=False)
            self.board.svg_widget.update()
        self._apply_validation(validation)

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
            self.fen_input.setText(self._board_state.fen())
            self._apply_validation(validate_position(self._board_state))
        finally:
            self._syncing_fen = False

    def _apply_validation(self, validation) -> None:
        self.btn_apply.setEnabled(validation.is_valid)
        if validation.is_valid:
            self._validation_badge.setText(tr("play.editor.valid"))
            self._error_label.hide()
        else:
            self._validation_badge.setText(tr("play.editor.invalid"))
            self._error_label.setText(" ".join(validation.errors))
            self._error_label.show()

    def _emit_apply(self) -> None:
        if validate_position(self._board_state).is_valid:
            self.apply_requested.emit(self._board_state.fen(), self._chess960)
