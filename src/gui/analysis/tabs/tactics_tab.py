"""
Per-game Tactics tab.

A compact, scrollable timeline of validated tactical events for one side:
executed tactics, allowed punishments, missed chances, and pieces lost or won.
Clicking a row asks the host panel to jump the board to that move.

Presentation only: the data comes from ``tactics.report`` and all colours from
``Styles``.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.tactics.report import GameTacticEntry, GameTacticsReport
from src.gui.components import (
    Card,
    CardSize,
    CardVariant,
    ElidedLabel,
    EmptyState,
    IconLabel,
    Label,
    SegmentedControl,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.tactics_meta import classification_tone, motif_meta
from src.gui.utils.layout import clear_layout
from src.i18n import tr

_PIECE_ICONS: dict[str, str] = {
    "pawn": "chess-pawn",
    "knight": "chess-knight",
    "bishop": "chess-bishop",
    "rook": "chess-rook",
    "queen": "chess-queen",
    "king": "chess-king",
}


class TacticRow(Card):
    """One clickable tactical event."""

    move_requested = pyqtSignal(int)

    def __init__(self, entry: GameTacticEntry, parent: QWidget | None = None) -> None:
        self.entry = entry
        super().__init__(
            variant=CardVariant.GHOST,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(8, 6),
            spacing=10,
            radius=6,
            clickable=True,
            tooltip=self._tooltip(),
            accessible_name=self._accessible_name(),
            object_name="TacticRow",
            on_click=lambda: self.move_requested.emit(self.entry.move_index),
            parent=parent,
        )
        self._build()
        self.refresh_styles()

    def _build(self) -> None:
        layout = self.body_layout
        layout.setSpacing(10)

        icon_frame = QFrame()
        icon_frame.setObjectName("TacticIcon")
        icon_frame.setFixedSize(32, 32)
        icon_layout = QVBoxLayout(icon_frame)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_layout.addWidget(
            IconLabel(_row_icon(self.entry), size=15, color=_row_color(self.entry))
        )
        layout.addWidget(icon_frame, 0, Qt.AlignmentFlag.AlignTop)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(1)

        primary = Label(self.entry.move_label, role=TextRole.CAPTION_STRONG)
        primary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        text_layout.addWidget(primary)

        secondary_text = _secondary_text(self.entry)
        secondary = ElidedLabel(
            secondary_text, role=TextRole.MICRO, tone=TextTone.SECONDARY
        )
        secondary.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        text_layout.addWidget(secondary)
        layout.addLayout(text_layout, 1)

        trailing = QHBoxLayout()
        trailing.setSpacing(8)
        trailing.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        if self.entry.classification:
            classification = Label(
                self.entry.classification,
                role=TextRole.MICRO_STRONG,
                tone=classification_tone(self.entry.classification),
            )
            classification.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            trailing.addWidget(classification)
        trailing.addWidget(
            IconLabel("chevron-right", size=10, tone=TextTone.MUTED)
        )
        layout.addLayout(trailing, 0)

    def set_active(self, active: bool) -> None:
        if bool(self.property("active")) == active:
            return
        super().set_active(active)
        self.set_accent_stripe(active)

    def refresh_styles(self) -> None:
        """Row states are global; only the motif tint is instance data."""
        super().refresh_styles()
        color = _row_color(self.entry)
        self.setStyleSheet(
            f"QFrame#TacticIcon {{ background-color: {color}15; border-radius: 6px; }}"
        )

    def _accessible_name(self) -> str:
        parts = [self.entry.move_label, motif_meta(self.entry.motif).label]
        if self.entry.classification:
            parts.append(self.entry.classification)
        parts.append("Jump to this move")
        return ", ".join(parts)

    def _tooltip(self) -> str:
        meta = motif_meta(self.entry.motif)
        lines = [meta.label, meta.description]
        if self.entry.summary:
            lines.append(self.entry.summary)
        lines.extend(self.entry.details)
        if self.entry.eval_text:
            lines.append(f"Eval: {self.entry.eval_text}")
        lines.append("Open this move")
        return "\n".join(lines)


class TacticsTab(QWidget):
    """Scrollable per-game tactical timeline with a White/Black side toggle."""

    move_requested = pyqtSignal(int)

    SECTIONS: tuple[tuple[str, Callable[[], str]], ...] = (
        ("executed", lambda: tr("tactics.section.executed")),
        ("allowed", lambda: tr("tactics.section.allowed")),
        ("missed", lambda: tr("tactics.section.missed")),
        ("lost", lambda: tr("tactics.section.lost")),
        ("won", lambda: tr("tactics.section.won")),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._reports: dict[str, GameTacticsReport] = {}
        self._players: dict[str, str] = {}
        self._result = ""
        self._selected_move: int | None = None
        self._rows: list[TacticRow] = []
        self._empty_message = tr("empty.tactics.analyze_game")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.side_control = SegmentedControl(
            ((tr("dialog.promotion.white"), "white"), (tr("dialog.promotion.black"), "black")),
            value="white",
            expand_items=True,
        )
        self.side_control.valueChanged.connect(self._on_side_changed)
        layout.addWidget(self.side_control)

        self.side_label = Label(
            "", role=TextRole.MICRO, tone=TextTone.SECONDARY, wrap=True
        )
        layout.addWidget(self.side_label)

        self.summary_label = Label(
            "", role=TextRole.MICRO, tone=TextTone.MUTED, wrap=True
        )
        layout.addWidget(self.summary_label)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        Styles.apply_transparent(self.scroll, borderless=False)

        self.content = QWidget()
        Styles.apply_transparent(self.content, borderless=False)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(8)
        self.scroll.setWidget(self.content)
        layout.addWidget(self.scroll, 1)

        self.show_empty(tr("empty.tactics.analyze_game"))

    def set_reports(
        self,
        reports: dict[str, GameTacticsReport],
        preferred_side: str,
        players: dict[str, str],
        result: str,
    ) -> None:
        """Load both side reports and render the preferred side."""
        self._reports = reports
        self._players = players
        self._result = result
        side = preferred_side if preferred_side in reports else "white"
        self.side_control.set_value(side, emit=False)
        self._render_current()

    def set_selected_move(self, index: int) -> None:
        self._selected_move = index
        for row in self._rows:
            row.set_active(row.entry.move_index == index)

    def show_empty(self, message: str) -> None:
        self._empty_message = message
        self._reports = {}
        self._rows = []
        self.side_label.clear()
        self.summary_label.clear()
        self._clear_content()
        self.content_layout.addWidget(EmptyState(message), 1)

    def refresh_styles(self) -> None:
        """Re-render tactic rows for their data-driven colours."""
        if self._reports:
            self._render_current()
        else:
            self.show_empty(self._empty_message)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _on_side_changed(self, side: str) -> None:
        self._render_current()

    def _render_current(self) -> None:
        report = self._reports.get(self.side_control.value())
        self._update_side_label()
        self._clear_content()
        self._rows = []

        if report is None or report.is_empty:
            self.summary_label.clear()
            side_key = self.side_control.value()
            side_label = (
                tr("dialog.promotion.white")
                if side_key == "white"
                else tr("dialog.promotion.black")
            )
            message = tr("empty.tactics.no_side_tactics", side=side_label)
            self._empty_message = message
            self.content_layout.addWidget(EmptyState(message), 1)
            return

        self._render_summary(report)
        for key, title_fn in self.SECTIONS:
            entries = getattr(report, key)
            if entries:
                self._render_section(title_fn(), entries)

        self.content_layout.addStretch(1)
        selected = self._selected_move if self._selected_move is not None else -1
        self.set_selected_move(selected)

    def _render_summary(self, report: GameTacticsReport) -> None:
        summary = report.summary
        parts: list[str] = []
        for key, label_fn in (
            ("executed", lambda count: tr("tactics.summary.executed", count=count)),
            ("allowed", lambda count: tr("tactics.summary.allowed", count=count)),
            ("missed", lambda count: tr("tactics.summary.missed", count=count)),
            ("lost", lambda count: tr("tactics.summary.lost", count=count)),
            ("won", lambda count: tr("tactics.summary.won", count=count)),
        ):
            count = summary[key]
            if count:
                parts.append(label_fn(count))
        self.summary_label.setText(" · ".join(parts))

    def _render_section(
        self,
        title: str,
        entries: tuple[GameTacticEntry, ...],
    ) -> None:
        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(2, 6, 2, 0)
        header_layout.setSpacing(6)
        header_layout.addWidget(
            Label(title.upper(), role=TextRole.MICRO_STRONG, tone=TextTone.MUTED)
        )
        header_layout.addStretch()
        header_layout.addWidget(
            Label(str(len(entries)), role=TextRole.MICRO, tone=TextTone.MUTED)
        )
        self.content_layout.addWidget(header)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet(Styles.get_divider_style())
        self.content_layout.addWidget(divider)

        for entry in entries:
            row = TacticRow(entry)
            row.move_requested.connect(self.move_requested.emit)
            self._rows.append(row)
            self.content_layout.addWidget(row)

        self.content_layout.addSpacing(4)

    def _update_side_label(self) -> None:
        name = (self._players.get(self.side_control.value()) or "").strip()
        parts = [name] if name else []
        if self._result and self._result != "*":
            parts.append(self._result)
        text = " · ".join(parts)
        self.side_label.setText(text)

    def _clear_content(self) -> None:
        clear_layout(self.content_layout)


def _row_icon(entry: GameTacticEntry) -> str:
    if entry.role in ("lost", "won") and entry.target_piece:
        return _PIECE_ICONS.get(entry.target_piece.lower(), "chess")
    return motif_meta(entry.motif).icon


def _row_color(entry: GameTacticEntry) -> str:
    if entry.role == "lost":
        return Styles.COLOR_MISTAKE
    if entry.role == "won":
        return Styles.COLOR_GOOD
    meta = motif_meta(entry.motif)
    return getattr(Styles, meta.color_attr, Styles.COLOR_ACCENT)


def _secondary_text(entry: GameTacticEntry) -> str:
    if entry.role in ("lost", "won"):
        return entry.summary
    meta = motif_meta(entry.motif)
    return meta.label + (f" · {entry.summary}" if entry.summary else "")


__all__ = ["TacticRow", "TacticsTab"]
