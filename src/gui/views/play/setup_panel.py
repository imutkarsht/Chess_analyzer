# SPDX-License-Identifier: GPL-3.0-only
"""Match setup panel for Play vs Engine."""

from __future__ import annotations

import chess
from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.play.models import ClockConfig, GameSetup, PositionSource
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
    Label,
    SegmentedControl,
    SliderCounter,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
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

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._fen = chess.STARTING_FEN
        self._chess960 = False
        self._source = PositionSource.INITIAL

        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(16)

        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        hdr.addWidget(Label(tr("play.setup.title"), role=TextRole.PAGE_TITLE))
        hdr.addWidget(
            Label(
                tr("play.setup.subtitle"),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
        )
        root.addLayout(hdr)

        body = QHBoxLayout()
        body.setSpacing(20)

        # Left: live Board preview
        preview_card = Card(size=CardSize.MD)
        preview_card.body_layout.addStretch(1)
        self.preview_board = Board(
            BoardConfig(
                interactive=False,
                show_eval_bar=False,
                show_best_move_arrow=False,
            )
        )
        self.preview_board.setFixedSize(400, 400)
        preview_card.body_layout.addWidget(self.preview_board)
        preview_card.body_layout.addStretch(1)
        self._meta_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        preview_card.body_layout.addWidget(self._meta_label)
        body.addWidget(preview_card, 0)

        # Right: configuration card
        cfg_card = Card(size=CardSize.LG)
        cl = cfg_card.body_layout
        cl.setSpacing(16)

        pos_hdr = QHBoxLayout()
        pos_hdr.addWidget(
            Label(tr("play.setup.position_label"), role=TextRole.BODY, weight=600)
        )
        pos_hdr.addStretch(1)
        self._handoff_badge = StatusBadge("", tone="neutral", size=BadgeSize.SM)
        self._handoff_badge.hide()
        pos_hdr.addWidget(self._handoff_badge)
        cl.addLayout(pos_hdr)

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
        cl.addWidget(self.position_control)

        cl.addWidget(Label(tr("play.setup.color_label"), role=TextRole.BODY, weight=600))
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
        cl.addWidget(self.color_control)

        elo_row = QHBoxLayout()
        elo_row.addWidget(
            Label(tr("play.setup.strength_label"), role=TextRole.BODY, weight=600)
        )
        elo_row.addStretch(1)
        self._tier_badge = StatusBadge(
            label_for_elo(1500), tone="accent", size=BadgeSize.SM
        )
        elo_row.addWidget(self._tier_badge)
        cl.addLayout(elo_row)

        self.elo_slider = SliderCounter(600, 3200, step=100, value=1500)
        self.elo_slider.editingFinished.connect(
            lambda: self._on_elo_changed(int(self.elo_slider.value()))
        )
        if hasattr(self.elo_slider, "slider"):
            self.elo_slider.slider.valueChanged.connect(self._on_elo_changed)
        cl.addWidget(self.elo_slider)

        cl.addWidget(Label(tr("play.setup.clock_label"), role=TextRole.BODY, weight=600))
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
        cl.addWidget(self.clock_control)

        toggles = QGridLayout()
        toggles.setHorizontalSpacing(16)
        toggles.setVerticalSpacing(10)
        self.chk_eval_bar = Checkbox(
            tr("play.setup.opt.eval_bar"), variant=CheckboxVariant.SWITCH
        )
        self.chk_eval_bar.setChecked(True)
        self.chk_takebacks = Checkbox(
            tr("play.setup.opt.takebacks"), variant=CheckboxVariant.SWITCH
        )
        self.chk_takebacks.setChecked(True)
        self.chk_hints = Checkbox(
            tr("play.setup.opt.hints"), variant=CheckboxVariant.SWITCH
        )
        self.chk_hints.setChecked(True)
        self.chk_chess960 = Checkbox(
            tr("play.setup.opt.chess960"), variant=CheckboxVariant.SWITCH
        )
        self.chk_chess960.setChecked(False)
        for idx, chk in enumerate(
            (self.chk_eval_bar, self.chk_takebacks, self.chk_hints, self.chk_chess960)
        ):
            toggles.addWidget(chk, idx // 2, idx % 2)
        cl.addLayout(toggles)

        self._no_engine_label = Label(
            tr("play.setup.no_engine"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        self._no_engine_label.hide()
        cl.addWidget(self._no_engine_label)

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
        self.btn_start = Button(
            tr("play.setup.start"),
            variant=ButtonVariant.FILLED,
            size=ButtonSize.MD,
            on_click=self._emit_start,
        )
        actions.addWidget(self.btn_start)
        cl.addLayout(actions)

        body.addWidget(cfg_card, 1)
        root.addLayout(body, 1)
        self._refresh_preview()

    def set_engine_available(self, available: bool) -> None:
        self.btn_start.setEnabled(bool(available))
        self._no_engine_label.setVisible(not available)

    def load_position(
        self,
        fen: str,
        *,
        source: PositionSource,
        chess960: bool = False,
    ) -> None:
        self._fen = fen or chess.STARTING_FEN
        self._chess960 = bool(chess960)
        self._source = source
        self.chk_chess960.setChecked(self._chess960)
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
        turn_text = (
            tr("play.setup.white_to_move")
            if board.turn is chess.WHITE
            else tr("play.setup.black_to_move")
        )
        self._meta_label.setText(f"{source_text} · {turn_text}")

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
            allow_hints=self.chk_hints.isChecked(),
            source=self._source,
        )
        self.start_requested.emit(setup)
