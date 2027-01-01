# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn hub: clean mode gallery, compact KPI strip, and Jump Back In."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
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
    IconLabel,
    Label,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.views.play.clock_controller import format_clock_ms
from src.i18n import tr


class PlayHub(QWidget):
    """Landing view for Play vs Engine, Retry Mistakes, and Puzzles."""

    play_engine_requested = pyqtSignal()
    retry_mistakes_requested = pyqtSignal()
    puzzles_requested = pyqtSignal()
    resume_session_requested = pyqtSignal(str)
    dismiss_session_requested = pyqtSignal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Shared page header bar (matches History / Explorer / Settings)
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(24, 12, 24, 12)
        header_layout.setSpacing(12)

        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title_col.addWidget(Label(tr("play.hub.title"), role=TextRole.PAGE_TITLE))
        title_col.addWidget(
            Label(
                tr("play.hub.subtitle"),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
        )
        header_layout.addLayout(title_col, 1)
        outer.addWidget(header_bar)

        # Scrollable body keeps spacing crisp on both compact and ultrawide windows.
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        Styles.apply_transparent(scroll)

        body_wrap = QWidget()
        Styles.apply_background(body_wrap)
        root = QVBoxLayout(body_wrap)
        root.setContentsMargins(24, 24, 24, 24)
        root.setSpacing(22)

        # 3 mode cards with icons and consistent button chrome
        cards_row = QHBoxLayout()
        cards_row.setSpacing(14)
        specs = (
            (
                "chess",
                tr("play.hub.mode.engine.title"),
                tr("play.hub.mode.engine.subtitle"),
                tr("play.hub.mode.engine.cta"),
                ButtonVariant.PRIMARY,
                self.play_engine_requested.emit,
            ),
            (
                "undo",
                tr("play.hub.mode.retry.title"),
                tr("play.hub.mode.retry.subtitle"),
                tr("play.hub.mode.retry.cta"),
                ButtonVariant.HOLLOW,
                self.retry_mistakes_requested.emit,
            ),
            (
                "puzzle-piece",
                tr("play.hub.mode.puzzles.title"),
                tr("play.hub.mode.puzzles.subtitle"),
                tr("play.hub.mode.puzzles.cta"),
                ButtonVariant.HOLLOW,
                self.puzzles_requested.emit,
            ),
        )
        for icon_name, title, subtitle, cta, variant, callback in specs:
            card = Card(
                variant=CardVariant.DEFAULT,
                size=CardSize.MD,
                clickable=True,
                hoverable=True,
            )
            cl = card.body_layout
            cl.setSpacing(10)

            top = QHBoxLayout()
            top.setSpacing(10)
            icon_lbl = IconLabel(icon_name, size=20, tone=TextTone.ACCENT)
            top.addWidget(icon_lbl, 0, Qt.AlignmentFlag.AlignTop)
            text_col = QVBoxLayout()
            text_col.setSpacing(2)
            text_col.addWidget(
                Label(title, role=TextRole.SECTION_TITLE, weight=600)
            )
            desc = Label(
                subtitle,
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
                wrap=True,
            )
            text_col.addWidget(desc)
            top.addLayout(text_col, 1)
            cl.addLayout(top)

            cl.addStretch(1)
            cl.addWidget(
                Button(
                    cta,
                    variant=variant,
                    size=ButtonSize.MD,
                    full_width=True,
                    on_click=callback,
                )
            )
            card.clicked.connect(callback)
            cards_row.addWidget(card, 1)
        root.addLayout(cards_row)

        # Compact 4-stat KPI strip
        self._stat_values: dict[str, Label] = {}
        stats_row = QHBoxLayout()
        stats_row.setSpacing(12)
        for icon_name, key, label_text in (
            ("trophy", "record", tr("play.hub.stat.record")),
            ("check-circle", "mistakes", tr("play.hub.stat.mistakes")),
            ("puzzle-piece", "puzzles", tr("play.hub.stat.puzzles")),
            ("bullseye", "accuracy", tr("play.hub.stat.accuracy")),
        ):
            sc = Card(variant=CardVariant.SUBTLE, size=CardSize.SM)
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(IconLabel(icon_name, size=16, tone=TextTone.MUTED))
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(
                Label(label_text, role=TextRole.MICRO, tone=TextTone.SECONDARY)
            )
            val_lbl = Label("—", role=TextRole.SUBHEADING, weight=600)
            self._stat_values[key] = val_lbl
            col.addWidget(val_lbl)
            row.addLayout(col, 1)
            sc.body_layout.addLayout(row)
            stats_row.addWidget(sc, 1)
        root.addLayout(stats_row)

        # Jump Back In (ongoing engine games)
        jbi_section = QVBoxLayout()
        jbi_section.setSpacing(10)
        jbi_section.addWidget(
            Label(tr("play.hub.jump_back_in"), role=TextRole.SECTION_TITLE, weight=600)
        )
        self._jbi_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        self._jbi_layout = self._jbi_card.body_layout
        self._jbi_layout.setSpacing(10)
        jbi_section.addWidget(self._jbi_card)
        root.addLayout(jbi_section)

        root.addStretch(1)
        scroll.setWidget(body_wrap)
        outer.addWidget(scroll, 1)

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

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
            elif item.layout() is not None:
                sub = item.layout()
                self._clear_layout(sub)
                sub.setParent(None)
                sub.deleteLater()

    def set_ongoing_sessions(self, summaries: list[OngoingGameSummary]) -> None:
        self._clear_layout(self._jbi_layout)

        if not summaries:
            empty_row = QHBoxLayout()
            empty_row.setSpacing(12)
            empty_row.addWidget(IconLabel("clock", size=18, tone=TextTone.MUTED))
            empty_row.addWidget(
                Label(
                    tr("play.hub.empty_ongoing"),
                    role=TextRole.BODY,
                    tone=TextTone.SECONDARY,
                ),
                1,
            )
            self._jbi_layout.addLayout(empty_row)
            return

        for idx, summary in enumerate(summaries):
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(IconLabel("chess", size=18, tone=TextTone.ACCENT))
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
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.resume_session_requested.emit(s),
                )
            )
            row.addWidget(
                Button(
                    tr("play.hub.dismiss"),
                    variant=ButtonVariant.HOLLOW,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.dismiss_session_requested.emit(s),
                )
            )
            self._jbi_layout.addLayout(row)
            if idx < len(summaries) - 1:
                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.HLine)
                self._jbi_layout.addWidget(sep)
