# SPDX-License-Identifier: GPL-3.0-only
"""Match setup panel for Play vs Engine."""

from __future__ import annotations

import random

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

from src.backend.play.models import ClockConfig, GameSetup, PositionSource
from src.backend.play.position_editor import validate_position
from src.backend.play.strength import label_for_elo, profile_for_elo
from src.gui.board.board import Board, BoardConfig
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    Checkbox,
    CheckboxVariant,
    ElidedLabel,
    Label,
    SegmentedControl,
    SliderCounter,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.gui.styles import Styles
from src.i18n import tr

_CLOCK_OPTIONS: dict[str, ClockConfig] = {
    "none": ClockConfig(None, 0),
    "1+0": ClockConfig(60, 0),
    "3+2": ClockConfig(180, 2),
    "5+0": ClockConfig(300, 0),
    "10+0": ClockConfig(600, 0),
}


class PlaySetupPanel(QWidget):
    """Configure position, side, Stockfish strength, clock, and match toggles."""

    start_requested = pyqtSignal(object)  # emits GameSetup
    back_requested = pyqtSignal()
    custom_position_requested = pyqtSignal(str, bool)  # fen, chess960

    def __init__(self, parent: QWidget | None = None, *, config_manager=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self._fen = chess.STARTING_FEN
        self._chess960 = False
        self._chess960_id: int | None = None
        self._syncing_chess960 = False
        self._engine_available = True
        self._source = PositionSource.INITIAL

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Shared single-line header bar matching Explorer / History
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 8, 20, 8)
        header_layout.setSpacing(12)

        header_layout.addWidget(
            Label(tr("play.setup.title"), role=TextRole.SUBHEADING, weight=700)
        )
        header_layout.addWidget(
            ElidedLabel(
                tr("play.setup.subtitle"),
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

        # Main split: expanding Board hero on the left (~65%), compact inspector on the right.
        body = QHBoxLayout()
        body.setContentsMargins(16, 16, 16, 16)
        body.setSpacing(20)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(6)

        self.preview_board = Board(
            BoardConfig(
                interactive=False,
                show_eval_bar=False,
                show_best_move_arrow=False,
            )
        )
        self.preview_board.setMinimumSize(360, 360)
        left_col.addWidget(self.preview_board, 1)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(8, 0, 8, 0)
        self._meta_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        meta_row.addWidget(self._meta_label)
        meta_row.addStretch(1)
        self._handoff_badge = StatusBadge("", tone="accent", size=BadgeSize.SM)
        self._handoff_badge.hide()
        meta_row.addWidget(self._handoff_badge)
        left_col.addLayout(meta_row)

        body.addLayout(left_col, 1)

        # Right: compact shadcn-style inspector column (capped width like Explorer right rail)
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

        cfg_card = Card(size=CardSize.LG)
        cl = cfg_card.body_layout
        cl.setSpacing(18)

        pos_group = QVBoxLayout()
        pos_group.setSpacing(6)
        pos_group.addWidget(
            Label(tr("play.setup.position_label"), role=TextRole.CAPTION, weight=600)
        )
        self.position_control = SegmentedControl(
            [
                (tr("play.setup.position.initial"), "initial"),
                (tr("play.setup.position.custom"), "custom"),
            ],
            value="initial",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.position_control.valueChanged.connect(self._on_position_choice)
        pos_group.addWidget(self.position_control)
        cl.addLayout(pos_group)

        color_group = QVBoxLayout()
        color_group.setSpacing(6)
        color_group.addWidget(
            Label(tr("play.setup.color_label"), role=TextRole.CAPTION, weight=600)
        )
        self.color_control = SegmentedControl(
            [
                (tr("play.setup.color.white"), "white"),
                (tr("play.setup.color.random"), "random"),
                (tr("play.setup.color.black"), "black"),
            ],
            value="white",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.color_control.valueChanged.connect(self._on_color_changed)
        color_group.addWidget(self.color_control)
        cl.addLayout(color_group)

        elo_group = QVBoxLayout()
        elo_group.setSpacing(6)
        elo_row = QHBoxLayout()
        elo_row.addWidget(
            Label(tr("play.setup.strength_label"), role=TextRole.CAPTION, weight=600)
        )
        elo_row.addStretch(1)
        self._tier_badge = StatusBadge(
            label_for_elo(1500), tone="accent", size=BadgeSize.SM
        )
        elo_row.addWidget(self._tier_badge)
        elo_group.addLayout(elo_row)

        self.elo_slider = SliderCounter(600, 3200, step=100, value=1500)
        self.elo_slider.editingFinished.connect(
            lambda: self._on_elo_changed(int(self.elo_slider.value()))
        )
        if hasattr(self.elo_slider, "slider"):
            self.elo_slider.slider.valueChanged.connect(self._on_elo_changed)
        elo_group.addWidget(self.elo_slider)
        cl.addLayout(elo_group)

        clock_group = QVBoxLayout()
        clock_group.setSpacing(6)
        clock_group.addWidget(
            Label(tr("play.setup.clock_label"), role=TextRole.CAPTION, weight=600)
        )
        self.clock_control = SegmentedControl(
            [
                (tr("play.setup.clock.untimed"), "none"),
                ("1+0", "1+0"),
                ("3+2", "3+2"),
                ("5+0", "5+0"),
                ("10+0", "10+0"),
            ],
            value="5+0",
            size=ButtonSize.SM,
            expand_items=True,
        )
        clock_group.addWidget(self.clock_control)
        cl.addLayout(clock_group)

        cl.addSpacing(2)

        toggles = QGridLayout()
        toggles.setHorizontalSpacing(14)
        toggles.setVerticalSpacing(12)
        self.chk_eval_bar = Checkbox(
            tr("play.setup.opt.eval_bar"), variant=CheckboxVariant.SWITCH
        )
        self.chk_eval_bar.setChecked(False)
        self.chk_takebacks = Checkbox(
            tr("play.setup.opt.takebacks"), variant=CheckboxVariant.SWITCH
        )
        self.chk_takebacks.setChecked(True)
        self.chk_hints = Checkbox(
            tr("play.setup.opt.hints"), variant=CheckboxVariant.SWITCH
        )
        self.chk_hints.setChecked(False)
        self.chk_hints.hide()
        self.chk_premoves = Checkbox(
            tr("play.setup.opt.premoves"), variant=CheckboxVariant.SWITCH
        )
        self.chk_premoves.setChecked(True)
        self.chk_chess960 = Checkbox(
            tr("play.setup.opt.chess960"), variant=CheckboxVariant.SWITCH
        )
        self.chk_chess960.setChecked(False)
        self.chk_chess960.toggled.connect(self._on_chess960_toggled)
        for idx, chk in enumerate(
            (
                self.chk_eval_bar,
                self.chk_takebacks,
                self.chk_premoves,
                self.chk_chess960,
            )
        ):
            toggles.addWidget(chk, idx // 2, idx % 2)
        cl.addLayout(toggles)

        self._no_engine_label = Label(
            tr("play.setup.no_engine"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        self._no_engine_label.hide()
        cl.addWidget(self._no_engine_label)

        cl.addStretch(1)
        scroll.setWidget(cfg_card)
        right_layout.addWidget(scroll, 1)

        self.btn_start = Button(
            tr("play.setup.start"),
            variant=ButtonVariant.PRIMARY,
            size=ButtonSize.LG,
            full_width=True,
            icon="play",
            on_click=self._emit_start,
        )
        right_layout.addWidget(self.btn_start)

        body.addWidget(right_wrap, 0)
        outer.addLayout(body, 1)
        self.apply_defaults_from_config()
        self._refresh_preview()

    def apply_defaults_from_config(self) -> None:
        """Apply user Play & Learn defaults from Settings when configured."""
        cfg = self.config_manager
        if cfg is None:
            return
        try:
            elo = int(cfg.get("play_default_elo", 1500) or 1500)
        except (TypeError, ValueError):
            elo = 1500
        elo = max(600, min(3200, (elo // 100) * 100))
        if hasattr(self.elo_slider, "setValue"):
            self.elo_slider.setValue(elo)
        elif hasattr(self.elo_slider, "slider"):
            self.elo_slider.slider.setValue(elo)
        self._on_elo_changed(elo)

        clock_key = str(cfg.get("play_default_clock", "5+0") or "5+0")
        if clock_key in _CLOCK_OPTIONS:
            self.clock_control.set_value(clock_key, emit=False)

        self.chk_eval_bar.setChecked(bool(cfg.get("play_default_eval_bar", False)))
        self.chk_premoves.setChecked(bool(cfg.get("play_default_premoves", True)))
        self.chk_takebacks.setChecked(bool(cfg.get("play_default_takebacks", True)))

    def set_engine_available(self, available: bool) -> None:
        self._engine_available = bool(available)
        self._update_start_availability()

    def _update_start_availability(self) -> None:
        if not self._engine_available:
            self.btn_start.setEnabled(False)
            self._no_engine_label.setText(tr("play.setup.no_engine"))
            self._no_engine_label.show()
            return
        board = chess.Board(self._fen, chess960=self._chess960)
        validation = validate_position(board)
        self.btn_start.setEnabled(validation.is_valid)
        if validation.is_valid:
            self._no_engine_label.hide()
        else:
            self._no_engine_label.setText(" ".join(validation.errors))
            self._no_engine_label.show()

    def load_position(
        self,
        fen: str,
        *,
        source: PositionSource,
        chess960: bool = False,
        chess960_id: int | None = None,
    ) -> None:
        self._fen = fen or chess.STARTING_FEN
        self._chess960 = bool(chess960)
        self._chess960_id = chess960_id
        self._source = source
        self._syncing_chess960 = True
        try:
            self.chk_chess960.setChecked(self._chess960)
            self.position_control.set_value(
                "custom" if source is PositionSource.CUSTOM else "initial",
                emit=False,
            )
        finally:
            self._syncing_chess960 = False
        if source in (PositionSource.ANALYSIS, PositionSource.EXPLORER):
            badge_text = (
                tr("play.setup.source.analysis")
                if source is PositionSource.ANALYSIS
                else tr("play.setup.source.explorer")
            )
            self._handoff_badge.setText(badge_text)
            self._handoff_badge.show()
        else:
            self._handoff_badge.hide()
        self._refresh_preview()

    def _on_chess960_toggled(self, checked: bool) -> None:
        if self._syncing_chess960:
            return
        if self._source is PositionSource.INITIAL:
            if checked:
                pos_id = random.randint(0, 959)
                board = chess.Board.from_chess960_pos(pos_id)
                self._fen = board.fen()
                self._chess960 = True
                self._chess960_id = pos_id
            else:
                self._fen = chess.STARTING_FEN
                self._chess960 = False
                self._chess960_id = None
        else:
            self._chess960 = bool(checked)
            self._chess960_id = None
        self._refresh_preview()

    def _on_position_choice(self, value: str) -> None:
        if value == "initial":
            self.load_position(
                chess.STARTING_FEN, source=PositionSource.INITIAL, chess960=False
            )
        elif value == "custom":
            self.custom_position_requested.emit(self._fen, self._chess960)

    def _on_color_changed(self, value: str) -> None:
        self.preview_board.is_flipped = value == "black"
        self.preview_board.svg_widget.update()

    def _on_elo_changed(self, value: int) -> None:
        self._tier_badge.setText(label_for_elo(int(value)))

    def _refresh_preview(self) -> None:
        board = chess.Board(self._fen, chess960=self._chess960)
        self.preview_board.board = board
        self.preview_board.is_chess960 = self._chess960
        self.preview_board.is_flipped = self.color_control.value() == "black"
        self.preview_board.svg_widget.update()
        source_labels = {
            PositionSource.INITIAL: tr("play.setup.source.initial"),
            PositionSource.CUSTOM: tr("play.setup.source.custom"),
            PositionSource.ANALYSIS: tr("play.setup.source.analysis"),
            PositionSource.EXPLORER: tr("play.setup.source.explorer"),
            PositionSource.PGN: tr("play.setup.source.custom"),
        }
        source_text = source_labels.get(self._source, tr("play.setup.source.initial"))
        if self._chess960 and self._chess960_id is not None:
            source_text = f"Chess960 #{self._chess960_id}"
        turn_text = (
            tr("play.setup.white_to_move")
            if board.turn is chess.WHITE
            else tr("play.setup.black_to_move")
        )
        self._meta_label.setText(f"{source_text} · {turn_text}")
        self._update_start_availability()

    def _emit_start(self) -> None:
        color_val = self.color_control.value()
        player_color: chess.Color | None = None
        if color_val == "white":
            player_color = chess.WHITE
        elif color_val == "black":
            player_color = chess.BLACK
        clock = _CLOCK_OPTIONS.get(
            str(self.clock_control.value()), ClockConfig(300, 0)
        )
        setup = GameSetup(
            starting_fen=self._fen,
            chess960=self.chk_chess960.isChecked(),
            player_color=player_color,
            strength=profile_for_elo(int(self.elo_slider.value())),
            clock=clock,
            show_eval_bar=self.chk_eval_bar.isChecked(),
            allow_takebacks=self.chk_takebacks.isChecked(),
            allow_hints=False,
            allow_premoves=self.chk_premoves.isChecked(),
            source=self._source,
        )
        self.start_requested.emit(setup)
