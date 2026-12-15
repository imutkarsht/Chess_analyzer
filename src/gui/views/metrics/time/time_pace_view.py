"""Move Pace page for the Time & Clock Analytics card."""

from __future__ import annotations

from PyQt6.QtWidgets import QHBoxLayout, QWidget

from src.gui.components import Card, CardSize, CardVariant, Label, TextRole, TextTone
from src.gui.utils.layout import clear_layout
from src.gui.views.metrics.lazy_view import LazyRenderView
from src.gui.views.metrics.time.panels import NoClockBanner, StatPanel
from src.i18n import tr, trn


class PaceView(LazyRenderView):
    """Thinking time across phases and decision quality."""

    PHASES = (
        (
            lambda: tr("stats.phase.opening.title"),
            "opening",
            "chess-pawn",
            lambda: tr("stats.phase.opening.moves"),
        ),
        (
            lambda: tr("stats.phase.middlegame.title"),
            "middlegame",
            "chess-knight",
            lambda: tr("stats.phase.middlegame.moves"),
        ),
        (
            lambda: tr("stats.phase.endgame.title"),
            "endgame",
            "chess-king",
            lambda: tr("stats.phase.endgame.moves"),
        ),
    )

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent, spacing=12)
        self._time_data: dict = {}
        self._has_clock = False

    def set_data(self, time_data: dict, has_clock: bool) -> None:
        self._time_data = time_data or {}
        self._has_clock = has_clock
        self._dirty = True

    def _render(self) -> None:
        clear_layout(self._layout)

        if not self._has_clock:
            self._layout.addWidget(
                NoClockBanner(tr("stats.time.pace.no_clock_note"))
            )
            return

        phase_pace = self._time_data.get("phase_pace", {})
        pillars_row = QHBoxLayout()
        pillars_row.setSpacing(10)
        for title_fn, key, icon_name, move_range_fn in self.PHASES:
            info = phase_pace.get(key, {})
            avg_t = info.get("avg_time", 0.0)
            moves = info.get("moves_count", 0)
            pillars_row.addWidget(
                StatPanel(
                    object_name="pace_pillar",
                    title=title_fn(),
                    value=tr("stats.time.seconds_value", sec=f"{avg_t:.1f}"),
                    description=trn(
                        "stats.time.pace.phase_desc",
                        moves,
                        moves=moves,
                        range=move_range_fn(),
                    ),
                    icon_name=icon_name,
                    variant=CardVariant.SUBTLE,
                    radius=8,
                    title_size=13,
                    value_size=24,
                    padding=(14, 10),
                    spacing=3,
                )
            )
        self._layout.addLayout(pillars_row)
        self._layout.addWidget(self._build_decision_quality())

    def _build_decision_quality(self) -> Card:
        quality_pace = self._time_data.get("quality_pace", {})
        best_info = quality_pace.get("best", {})
        blunder_info = quality_pace.get("blunder", {})

        best_t = best_info.get("avg_time", 0.0)
        best_m = best_info.get("moves_count", 0)
        blund_t = blunder_info.get("avg_time", 0.0)
        blund_m = blunder_info.get("moves_count", 0)

        card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            padding=(12, 10),
            spacing=8,
            radius=8,
            object_name="dq_card",
        )
        layout = card.body_layout
        layout.setSpacing(8)

        title = Label(
            tr("stats.time.pace.dq_title"),
            role=TextRole.BODY,
            weight=700,
        )
        layout.addWidget(title)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(
            StatPanel(
                object_name="best_box",
                title=tr("stats.time.pace.best_title"),
                value=tr("stats.time.seconds_value", sec=f"{best_t:.1f}"),
                description=trn(
                    "stats.time.pace.best_desc",
                    best_m,
                    count=best_m,
                ),
                title_tone=TextTone.BEST,
                title_size=11,
                title_weight=600,
                value_size=20,
                description_tone=TextTone.MUTED,
                variant=CardVariant.DEFAULT,
                radius=6,
                padding=(12, 8),
                spacing=3,
            )
        )
        row.addWidget(
            StatPanel(
                object_name="blund_box",
                title=tr("stats.time.pace.blunder_title"),
                value=tr("stats.time.seconds_value", sec=f"{blund_t:.1f}"),
                description=trn(
                    "stats.time.pace.blunder_desc",
                    blund_m,
                    count=blund_m,
                ),
                title_tone=TextTone.BLUNDER,
                title_size=11,
                title_weight=600,
                value_size=20,
                description_tone=TextTone.MUTED,
                variant=CardVariant.DEFAULT,
                radius=6,
                padding=(12, 8),
                spacing=3,
            )
        )
        layout.addLayout(row)

        if best_t > 0 and blund_t > 0:
            ratio = blund_t / best_t
            if ratio > 1.2:
                insight_text = tr(
                    "stats.time.pace.insight.longer", ratio=f"{ratio:.1f}"
                )
            elif ratio < 0.8:
                inv_ratio = 1.0 / ratio
                insight_text = tr(
                    "stats.time.pace.insight.faster", ratio=f"{inv_ratio:.1f}"
                )
            else:
                insight_text = tr("stats.time.pace.insight.even")

            insight = Label(
                insight_text,
                role=TextRole.MICRO,
                tone=TextTone.SECONDARY,
                wrap=True,
            )
            layout.addWidget(insight)

        return card
