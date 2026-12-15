"""Time Trouble page for the Time & Clock Analytics card."""

from __future__ import annotations

import math

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from src.gui.components import Card, CardSize, CardVariant, Label, TextRole, TextTone
from src.gui.styles import Styles
from src.gui.utils.layout import clear_layout
from src.gui.views.metrics.lazy_view import LazyRenderView
from src.gui.views.metrics.time.panels import NoClockBanner, StatPanel
from src.i18n import tr, trn


class TroubleView(LazyRenderView):
    """Error rates under time pressure versus normal clock."""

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
                NoClockBanner(tr("stats.time.trouble.no_clock_note"))
            )
            return

        trouble = self._time_data.get("time_trouble", {})
        normal_moves = trouble.get("normal_moves", 0)
        normal_blunders = trouble.get("normal_blunders", 0)
        normal_pct = trouble.get("normal_blunder_pct", 0.0)
        trouble_moves = trouble.get("trouble_moves", 0)
        trouble_blunders = trouble.get("trouble_blunders", 0)
        trouble_pct = trouble.get("trouble_blunder_pct", 0.0)
        panic_mult = trouble.get("panic_multiplier", 1.0)
        timeouts = trouble.get("total_time_losses", 0)

        comparison = QHBoxLayout()
        comparison.setSpacing(10)
        comparison.addWidget(
            StatPanel(
                object_name="nc_card",
                title=tr("stats.time.trouble.normal_title"),
                threshold=tr("stats.time.trouble.normal_threshold"),
                value=f"{normal_pct:.1f}%",
                description=trn(
                    "stats.time.trouble.normal_desc",
                    normal_moves,
                    errors=normal_blunders,
                    moves=normal_moves,
                ),
                icon_name="shield-alt",
                icon_color=Styles.COLOR_RESULT_WIN,
                variant=CardVariant.SUBTLE,
                radius=8,
                padding=(14, 12),
                title_size=12,
                value_size=24,
                spacing=4,
            )
        )
        comparison.addWidget(
            StatPanel(
                object_name="tt_card",
                title=tr("stats.time.trouble.trouble_title"),
                threshold=tr("stats.time.trouble.trouble_threshold"),
                value=f"{trouble_pct:.1f}%",
                description=trn(
                    "stats.time.trouble.trouble_desc",
                    trouble_moves,
                    errors=trouble_blunders,
                    moves=trouble_moves,
                ),
                icon_name="tachometer-alt",
                icon_color=Styles.COLOR_BLUNDER,
                variant=CardVariant.SUBTLE,
                border_color=Styles.COLOR_BLUNDER if panic_mult > 1.2 else None,
                value_tone=(
                    TextTone.BLUNDER if panic_mult > 1.2 else TextTone.BEST
                ),
                radius=8,
                padding=(14, 12),
                title_size=12,
                value_size=24,
                spacing=4,
            )
        )
        self._layout.addLayout(comparison)
        self._layout.addWidget(
            self._build_panic_banner(
                panic_mult=panic_mult,
                trouble_pct=trouble_pct,
                normal_pct=normal_pct,
                trouble_moves=trouble_moves,
                timeouts=timeouts,
            )
        )

    def _build_panic_banner(
        self,
        *,
        panic_mult: float,
        trouble_pct: float,
        normal_pct: float,
        trouble_moves: int,
        timeouts: int,
    ) -> Card:
        banner = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            orientation="horizontal",
            padding=(12, 10),
            spacing=12,
            radius=8,
            object_name="TimeTroubleBanner",
        )
        layout = banner.body_layout
        layout.setSpacing(12)

        info = QVBoxLayout()
        info.setSpacing(2)

        if math.isinf(panic_mult):
            banner_title = tr("stats.time.trouble.banner.inf_title")
            banner_desc = tr(
                "stats.time.trouble.banner.high_desc",
                trouble_pct=f"{trouble_pct:.1f}",
                normal_pct=f"{normal_pct:.1f}",
            )
            title_tone = TextTone.BLUNDER
        elif panic_mult > 1.2:
            banner_title = tr(
                "stats.time.trouble.banner.mult_title",
                mult=f"{panic_mult:.1f}",
            )
            banner_desc = tr(
                "stats.time.trouble.banner.high_desc",
                trouble_pct=f"{trouble_pct:.1f}",
                normal_pct=f"{normal_pct:.1f}",
            )
            title_tone = TextTone.BLUNDER
        elif panic_mult <= 0.8 and trouble_moves > 0:
            banner_title = tr("stats.time.trouble.banner.disciplined_title")
            banner_desc = tr(
                "stats.time.trouble.banner.disciplined_desc",
                trouble_pct=f"{trouble_pct:.1f}",
                normal_pct=f"{normal_pct:.1f}",
            )
            title_tone = TextTone.RESULT_WIN
        else:
            banner_title = tr("stats.time.trouble.banner.stable_title")
            banner_desc = tr("stats.time.trouble.banner.stable_desc")
            title_tone = TextTone.PRIMARY

        title = Label(
            banner_title,
            role=TextRole.BODY,
            weight=700,
            tone=title_tone,
        )
        info.addWidget(title)

        desc = Label(
            banner_desc,
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        info.addWidget(desc)
        layout.addLayout(info, stretch=1)

        pill = Card(
            variant=CardVariant.DEFAULT,
            size=CardSize.COMPACT,
            padding=(12, 6),
            spacing=2,
            radius=6,
            object_name="to_pill",
        )
        pill_layout = pill.body_layout
        pill_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        count = Label(
            str(timeouts),
            role=TextRole.SUBHEADING,
            weight=800,
            tone=(
                TextTone.BLUNDER if timeouts > 0 else TextTone.PRIMARY
            ),
        )
        count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill_layout.addWidget(count)

        label = Label(
            tr("stats.time.trouble.timeouts"),
            role=TextRole.MICRO,
            size=9,
            weight=600,
            tone=TextTone.MUTED,
        )
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pill_layout.addWidget(label)

        layout.addWidget(pill)
        return banner
