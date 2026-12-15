"""Formats page for the Time & Clock Analytics card."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from src.gui.components import (
    Card,
    CardSize,
    CardVariant,
    EmptyState,
    Label,
    SegmentedBar,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.utils.layout import clear_layout
from src.gui.views.metrics.lazy_view import LazyRenderView
from src.gui.views.metrics.time.panels import IconTile
from src.i18n import tr, trn

_FORMAT_NAME_LABELS = {
    "Bullet": lambda: tr("stats.time.format.bullet"),
    "Blitz": lambda: tr("stats.time.format.blitz"),
    "Rapid": lambda: tr("stats.time.format.rapid"),
    "Classical": lambda: tr("stats.time.format.classical"),
    "Chess960": lambda: tr("stats.time.format.chess960"),
    "UltraBullet": lambda: tr("stats.time.format.ultrabullet"),
}


class FormatsView(LazyRenderView):
    """Performance breakdown per speed category."""

    FORMAT_ICONS: dict[str, str] = {
        "Bullet": "bolt",
        "Blitz": "stopwatch",
        "Rapid": "hourglass-half",
        "Classical": "chess-rook",
        "Chess960": "random",
        "UltraBullet": "tachometer-alt",
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, spacing=10)
        self._formats: dict[str, dict] = {}
        self._has_clock = False

    def set_data(self, formats: dict[str, dict], has_clock: bool) -> None:
        self._formats = formats or {}
        self._has_clock = has_clock
        self._dirty = True

    def _render(self) -> None:
        clear_layout(self._layout)

        if not self._formats and not self._has_clock:
            self._layout.addWidget(
                EmptyState(tr("stats.time.formats.empty"))
            )
            return

        preferred_order = ["Bullet", "Blitz", "Rapid", "Classical", "Chess960"]
        sorted_keys = sorted(
            self._formats.keys(),
            key=lambda key: (
                preferred_order.index(key) if key in preferred_order else 99,
                -self._formats[key]["games"],
            ),
        )
        for sp in sorted_keys:
            row = self._build_format_row(sp, self._formats[sp])
            if row is not None:
                self._layout.addWidget(row)
        # Push rows to the top so a single entry is not stretched to fill the card.
        self._layout.addStretch(1)

    def _build_format_row(self, sp: str, f_data: dict) -> Card | None:
        tot = f_data["games"]
        if tot == 0:
            return None

        w = f_data["wins"]
        d = f_data["draws"]
        losses = f_data["losses"]
        wr = f_data["win_rate"]
        acc = f_data["avg_accuracy"]
        avg_t = f_data.get("avg_move_time", 0.0)
        tl = f_data.get("time_losses", 0)
        icon_name = self.FORMAT_ICONS.get(sp, "chess-clock")
        name_builder = _FORMAT_NAME_LABELS.get(sp)
        display_name = name_builder() if name_builder is not None else sp

        row = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(8, 6),
            spacing=6,
            radius=8,
            object_name="format_row",
        )
        row_layout = row.body_layout
        row_layout.setSpacing(6)

        top_line = QHBoxLayout()
        top_line.setSpacing(10)
        top_line.addWidget(IconTile(icon_name))

        info_box = QVBoxLayout()
        info_box.setSpacing(1)
        name_lbl = Label(display_name, role=TextRole.BODY, weight=700)
        info_box.addWidget(name_lbl)

        record_lbl = Label(
            trn(
                "stats.time.formats.record",
                tot,
                count=tot,
                wins=w,
                draws=d,
                losses=losses,
            ),
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        info_box.addWidget(record_lbl)
        top_line.addLayout(info_box)
        top_line.addStretch()

        badges = QHBoxLayout()
        badges.setSpacing(6)
        wr_tone = TextTone.RESULT_WIN if wr >= 50.0 else TextTone.PRIMARY
        badges.addWidget(
            self._badge(
                tr("stats.time.formats.win_badge", pct=f"{wr:.1f}"),
                wr_tone,
                weight=700,
            )
        )
        if acc > 0:
            badges.addWidget(
                self._badge(
                    tr("stats.time.formats.acc_badge", pct=f"{acc:.1f}"),
                    TextTone.PRIMARY,
                )
            )
        if avg_t > 0:
            badges.addWidget(
                self._badge(
                    tr("stats.time.formats.pace_badge", sec=f"{avg_t:.1f}"),
                    TextTone.PRIMARY,
                )
            )
        if tl > 0:
            badges.addWidget(
                self._badge(
                    trn("stats.time.formats.timeouts_badge", tl, count=tl),
                    TextTone.BLUNDER,
                    weight=700,
                )
            )
        top_line.addLayout(badges)
        row_layout.addLayout(top_line)

        segments = []
        if w > 0:
            segments.append(
                (max(1, int(w / tot * 100)), Styles.COLOR_RESULT_WIN, None)
            )
        if d > 0:
            segments.append(
                (max(1, int(d / tot * 100)), Styles.COLOR_RESULT_DRAW, None)
            )
        if losses > 0:
            segments.append(
                (max(1, int(losses / tot * 100)), Styles.COLOR_RESULT_LOSS, None)
            )
        row_layout.addWidget(
            SegmentedBar(
                segments,
                height=6,
                radius=3,
                segment_radius=3,
                spacing=1,
                track_color=Styles.COLOR_SURFACE,
            )
        )
        return row

    @staticmethod
    def _badge(
        text: str,
        tone: TextTone,
        *,
        weight: int = 600,
    ) -> StatusBadge:
        return StatusBadge(
            text,
            tone,
            font_size=11,
            weight=weight,
            padding="3px 6px",
            radius=4,
        )
