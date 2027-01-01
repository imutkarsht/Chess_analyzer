# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn hub: clean mode gallery, compact stat strip, and Jump Back In."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.play.models import OngoingGameSummary
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Label,
    TextRole,
    TextTone,
)
from src.gui.views.play.clock_controller import format_clock_ms
from src.i18n import tr


class PlayHub(QWidget):
    """Clean landing view for Play vs Engine, Retry Mistakes, and Puzzles."""

    play_engine_requested = pyqtSignal()
    retry_mistakes_requested = pyqtSignal()
    puzzles_requested = pyqtSignal()
    resume_session_requested = pyqtSignal(str)
    dismiss_session_requested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        root = QVBoxLayout(self)
        root.setContentsMargins(28, 24, 28, 24)
        root.setSpacing(18)

        # Header
        hdr = QVBoxLayout()
        hdr.setSpacing(2)
        hdr.addWidget(Label(tr("play.hub.title"), role=TextRole.PAGE_TITLE))
        hdr.addWidget(
            Label(
                tr("play.hub.subtitle"),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
        )
        root.addLayout(hdr)

        # 3 clean mode cards
        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)
        specs = (
            (
                tr("play.hub.mode.engine.title"),
                tr("play.hub.mode.engine.subtitle"),
                tr("play.hub.mode.engine.cta"),
                ButtonVariant.FILLED,
                self.play_engine_requested.emit,
            ),
            (
                tr("play.hub.mode.retry.title"),
                tr("play.hub.mode.retry.subtitle"),
                tr("play.hub.mode.retry.cta"),
                ButtonVariant.GHOST,
                self.retry_mistakes_requested.emit,
            ),
            (
                tr("play.hub.mode.puzzles.title"),
                tr("play.hub.mode.puzzles.subtitle"),
                tr("play.hub.mode.puzzles.cta"),
                ButtonVariant.GHOST,
                self.puzzles_requested.emit,
            ),
        )
        for title, subtitle, cta, variant, callback in specs:
            card = Card(
                variant=CardVariant.DEFAULT,
                size=CardSize.MD,
                title=title,
                subtitle=subtitle,
                clickable=True,
                hoverable=True,
            )
            card.body_layout.addStretch(1)
            card.body_layout.addWidget(
                Button(cta, variant=variant, size=ButtonSize.MD, on_click=callback)
            )
            card.clicked.connect(callback)
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        # Compact 4-stat strip
        self._stat_values: dict[str, Label] = {}
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        for key, label_text in (
            ("record", tr("play.hub.stat.record")),
            ("mistakes", tr("play.hub.stat.mistakes")),
            ("puzzles", tr("play.hub.stat.puzzles")),
            ("accuracy", tr("play.hub.stat.accuracy")),
        ):
            sc = Card(variant=CardVariant.SUBTLE, size=CardSize.SM)
            sc.body_layout.setSpacing(2)
            sc.body_layout.addWidget(
                Label(label_text, role=TextRole.MICRO, tone=TextTone.SECONDARY)
            )
            val_lbl = Label("—", role=TextRole.SECTION_TITLE, weight=600)
            self._stat_values[key] = val_lbl
            sc.body_layout.addWidget(val_lbl)
            stats_row.addWidget(sc, 1)
        root.addLayout(stats_row)

        # Jump Back In (ongoing engine games)
        root.addWidget(
            Label(tr("play.hub.jump_back_in"), role=TextRole.SECTION_TITLE, weight=600)
        )
        self._jbi_card = Card(variant=CardVariant.DEFAULT, size=CardSize.SM)
        self._jbi_layout = self._jbi_card.body_layout
        self._jbi_layout.setSpacing(10)
        root.addWidget(self._jbi_card)
        root.addStretch(1)

        self.set_ongoing_sessions([])

    def set_stats(
        self,
        *,
        record: str = "—",
        mistakes: str = "—",
        puzzles: str = "—",
        accuracy: str = "—",
    ) -> None:
        self._stat_values["record"].setText(record)
        self._stat_values["mistakes"].setText(mistakes)
        self._stat_values["puzzles"].setText(puzzles)
        self._stat_values["accuracy"].setText(accuracy)

    def set_ongoing_sessions(self, summaries: list[OngoingGameSummary]) -> None:
        while self._jbi_layout.count():
            item = self._jbi_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                while item.layout().count():
                    child = item.layout().takeAt(0)
                    if child.widget() is not None:
                        child.widget().deleteLater()

        if not summaries:
            self._jbi_layout.addWidget(
                Label(
                    tr("play.hub.empty_ongoing"),
                    role=TextRole.CAPTION,
                    tone=TextTone.SECONDARY,
                )
            )
            return

        for idx, summary in enumerate(summaries):
            row = QHBoxLayout()
            info = QVBoxLayout()
            info.setSpacing(1)
            info.addWidget(
                Label(
                    tr("play.hub.vs_opponent", opponent=summary.opponent_label),
                    role=TextRole.BODY,
                    weight=600,
                )
            )
            clock_txt = (
                format_clock_ms(summary.active_clock_ms)
                if summary.active_clock_ms is not None
                else summary.time_control_label
            )
            meta = tr(
                "play.hub.ongoing_meta",
                clock=clock_txt,
                moves=max(1, (summary.move_count + 1) // 2),
            )
            info.addWidget(
                Label(meta, role=TextRole.MICRO, tone=TextTone.SECONDARY)
            )
            row.addLayout(info, 1)
            sid = summary.session_id
            row.addWidget(
                Button(
                    tr("play.hub.continue"),
                    variant=ButtonVariant.FILLED,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.resume_session_requested.emit(s),
                )
            )
            row.addWidget(
                Button(
                    tr("play.hub.dismiss"),
                    variant=ButtonVariant.GHOST,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.dismiss_session_requested.emit(s),
                )
            )
            self._jbi_layout.addLayout(row)
            if idx < len(summaries) - 1:
                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.HLine)
                self._jbi_layout.addWidget(sep)
