"""
Advantage Capitalization and Comeback Card.
Visualizes how effectively a player converts decisive leads (+3.0 pawns)
versus squandering them, and their fighting spirit / comeback rate when trailing (-3.0 pawns).
Clean, open design with zero cluttered box-in-a-box frames.
"""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.gui.components import (
    Card,
    CardSize,
    CardVariant,
    Label,
    SegmentedBar,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn


class AdvantageConversionCard(MetricCard):
    """
    Card visualizing game conversion and resilience:
    1. Advantage Capitalization: Win conversion from winning positions (>= +3.0 pawns).
    2. Choke / Throw Tracking: Distinguishing between drawn leads and thrown losses.
    3. Comeback / Resilience: Frequency of rescuing wins or draws from losing positions (<= -3.0 pawns).
    """

    drill_down_requested = pyqtSignal(str, str)  # (category, subcategory)

    def __init__(self, parent=None):
        self.stats: dict = {}

        self.action_badge = StatusBadge(tr("stats.advantage.badge"), tone="neutral")

        super().__init__(
            tr("stats.advantage.title"),
            parent=parent,
            min_height=280,
            action_widget=self.action_badge,
        )

    def _render_view(self):
        adv = self.stats.get("advantage_stats", {})
        total_games = self.stats.get("total", 0)

        hwa = adv.get("had_winning_advantage", 0)
        converted = adv.get("converted_advantage", 0)
        thrown = adv.get("thrown_losses", 0)
        squandered = adv.get("squandered_draws", 0)
        conv_rate = adv.get("conversion_rate", 0.0)

        hlp = adv.get("had_losing_position", 0)
        comeback_total = adv.get("comeback_drawn_or_won", 0)
        comeback_wins = adv.get("comeback_wins", 0)
        comeback_draws = adv.get("comeback_draws", 0)
        lost_deficit = max(0, hlp - comeback_total)
        comeback_rate = adv.get("comeback_rate", 0.0)

        # Update action badge
        if hwa > 0:
            throw_text = (
                tr("stats.advantage.badge_thrown", count=thrown)
                if thrown > 0
                else ""
            )
            self.action_badge.set_text(
                tr(
                    "stats.advantage.badge_conversion",
                    pct=f"{conv_rate:.0f}",
                    thrown_suffix=throw_text,
                )
            )
        else:
            self.action_badge.set_text(tr("stats.advantage.badge"))

        if total_games == 0:
            self.show_empty(tr("stats.advantage.empty"))
            return

        main_vbox = self.new_content(spacing=14).layout()
        main_vbox.setContentsMargins(4, 4, 4, 4)

        # ═══════════════════════════════════════════════════════════════
        #  1. TOP ROW: 2 CLEAN OPEN PANELS
        # ═══════════════════════════════════════════════════════════════
        hero_row = QHBoxLayout()
        hero_row.setSpacing(16)

        # Panel 1: Decisive Advantage
        adv_pillar = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            padding=(14, 12),
            spacing=8,
            radius=8,
            object_name="adv_pillar",
        )
        adv_vbox = adv_pillar.body_layout
        adv_vbox.setSpacing(8)

        adv_title = Label(
            tr("stats.advantage.decisive_title"),
            role=TextRole.CARD_TITLE,
            size=10,
            weight=700,
            tone=TextTone.SECONDARY,
        )
        adv_vbox.addWidget(adv_title)

        num_sub_layout = QHBoxLayout()
        num_sub_layout.setSpacing(10)
        num_sub_layout.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)

        adv_num = Label(
            f"{conv_rate:.1f}%" if hwa > 0 else tr("stats.common.na"),
            role=TextRole.STAT,
            tone=TextTone.RESULT_WIN,
        )
        num_sub_layout.addWidget(adv_num)

        adv_sub = Label(
            tr("stats.advantage.won_of_total", won=converted, total=hwa)
            if hwa > 0
            else tr("stats.advantage.no_leads"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        num_sub_layout.addWidget(adv_sub)
        num_sub_layout.addStretch()
        adv_vbox.addLayout(num_sub_layout)

        # Segmented conversion bar (clean 6px bar)
        if hwa > 0:
            win_w = max(1, int(converted / hwa * 100))
            draw_w = max(1, int(squandered / hwa * 100)) if squandered > 0 else 0
            loss_w = max(1, int(thrown / hwa * 100)) if thrown > 0 else 0

            segments = [(win_w, Styles.COLOR_RESULT_WIN, None)]
            if draw_w > 0:
                segments.append((draw_w, Styles.COLOR_RESULT_DRAW, None))
            if loss_w > 0:
                segments.append((loss_w, Styles.COLOR_BLUNDER, None))

            adv_vbox.addWidget(
                SegmentedBar(
                    segments,
                    height=6,
                    radius=3,
                    segment_radius=3,
                    spacing=2,
                    track_color=None,
                )
            )
        else:
            adv_vbox.addWidget(
                SegmentedBar(
                    height=6,
                    radius=3,
                    segment_radius=3,
                    spacing=2,
                    track_color=Styles.COLOR_BORDER,
                )
            )

        # Clean typography stats (NO nested box clutter)
        stats_line = QHBoxLayout()
        stats_line.setContentsMargins(0, 4, 0, 0)
        stats_line.setSpacing(8)

        def add_stat_col(
            layout: QHBoxLayout,
            value: int,
            label: str,
            tone: TextTone,
            subcategory: str | None = None,
            tooltip_text: str | None = None,
        ):
            w = QWidget()
            w.setObjectName("AdvantageStat")
            w.setStyleSheet("""
                QWidget#AdvantageStat {
                    background: transparent;
                    border-radius: 4px;
                }
                QWidget#AdvantageStat QLabel {
                    background: transparent;
                    border: none;
                }
            """)
            if subcategory and value > 0:
                w.setCursor(Qt.CursorShape.PointingHandCursor)
                if tooltip_text:
                    w.setToolTip(tooltip_text)
                w.mousePressEvent = lambda e, sc=subcategory: self.drill_down_requested.emit(
                    "advantage", sc
                )

            vl = QVBoxLayout(w)
            vl.setContentsMargins(4, 2, 4, 2)
            vl.setSpacing(1)
            vl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            v_lbl = Label(
                str(value),
                role=TextRole.SUBHEADING,
                weight=700,
                tone=tone,
            )
            v_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vl.addWidget(v_lbl)

            l_lbl = Label(
                label,
                role=TextRole.MICRO,
                size=10,
                weight=600,
                tone=TextTone.SECONDARY,
            )
            l_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            vl.addWidget(l_lbl)

            layout.addWidget(w)

        add_stat_col(
            stats_line,
            converted,
            tr("stats.advantage.stat.wins"),
            TextTone.RESULT_WIN,
        )
        add_stat_col(
            stats_line,
            squandered,
            tr("stats.advantage.stat.draws"),
            TextTone.PRIMARY,
            subcategory="squandered_draws",
            tooltip_text=tr("stats.advantage.tooltip.draws", count=squandered),
        )
        add_stat_col(
            stats_line,
            thrown,
            tr("stats.advantage.stat.thrown"),
            TextTone.BLUNDER if thrown > 0 else TextTone.SECONDARY,
            subcategory="thrown_losses",
            tooltip_text=tr("stats.advantage.tooltip.thrown", count=thrown),
        )
        adv_vbox.addLayout(stats_line)

        hero_row.addWidget(adv_pillar)

        # Panel 2: Decisive Deficit & Comeback
        comeback_pillar = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            padding=(14, 12),
            spacing=8,
            radius=8,
            object_name="comeback_pillar",
        )
        cb_vbox = comeback_pillar.body_layout
        cb_vbox.setSpacing(8)

        cb_title = Label(
            tr("stats.advantage.deficit_title"),
            role=TextRole.CARD_TITLE,
            size=10,
            weight=700,
            tone=TextTone.SECONDARY,
        )
        cb_vbox.addWidget(cb_title)

        cb_num_sub = QHBoxLayout()
        cb_num_sub.setSpacing(10)
        cb_num_sub.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)

        cb_num = Label(
            f"{comeback_rate:.1f}%" if hlp > 0 else tr("stats.common.na"),
            role=TextRole.STAT,
            tone=TextTone.ACCENT,
        )
        cb_num_sub.addWidget(cb_num)

        cb_sub = Label(
            tr("stats.advantage.saved_of_total", saved=comeback_total, total=hlp)
            if hlp > 0
            else tr("stats.advantage.no_deficits"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        cb_num_sub.addWidget(cb_sub)
        cb_num_sub.addStretch()
        cb_vbox.addLayout(cb_num_sub)

        # Segmented comeback bar
        if hlp > 0:
            res_w = max(1, int(comeback_total / hlp * 100)) if comeback_total > 0 else 0
            def_w = max(1, int(lost_deficit / hlp * 100)) if lost_deficit > 0 else 0

            segments = []
            if res_w > 0:
                segments.append((res_w, Styles.COLOR_ACCENT, None))
            if def_w > 0:
                segments.append((def_w, Styles.COLOR_BORDER, None))

            cb_vbox.addWidget(
                SegmentedBar(
                    segments,
                    height=6,
                    radius=3,
                    segment_radius=3,
                    spacing=2,
                    track_color=None,
                )
            )
        else:
            cb_vbox.addWidget(
                SegmentedBar(
                    height=6,
                    radius=3,
                    segment_radius=3,
                    spacing=2,
                    track_color=Styles.COLOR_BORDER,
                )
            )

        # Clean typography stats for Comeback
        cb_stats_line = QHBoxLayout()
        cb_stats_line.setContentsMargins(0, 4, 0, 0)
        cb_stats_line.setSpacing(8)

        add_stat_col(
            cb_stats_line,
            comeback_wins,
            tr("stats.advantage.stat.miracle_wins"),
            TextTone.ACCENT,
            subcategory="comeback_wins",
            tooltip_text=tr(
                "stats.advantage.tooltip.miracle_wins", count=comeback_wins
            ),
        )
        add_stat_col(
            cb_stats_line,
            comeback_draws,
            tr("stats.advantage.stat.saved_draws"),
            TextTone.PRIMARY,
            subcategory="comeback_draws",
            tooltip_text=tr(
                "stats.advantage.tooltip.saved_draws", count=comeback_draws
            ),
        )
        add_stat_col(
            cb_stats_line,
            lost_deficit,
            tr("stats.advantage.stat.defeats"),
            TextTone.SECONDARY,
        )
        cb_vbox.addLayout(cb_stats_line)

        hero_row.addWidget(comeback_pillar)
        main_vbox.addLayout(hero_row)

        # ═══════════════════════════════════════════════════════════════
        #  2. BOTTOM INSIGHT BANNER (Clean, non-boxy)
        # ═══════════════════════════════════════════════════════════════
        insight_frame = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(12, 10),
            spacing=10,
            radius=6,
            object_name="conversion_insight_frame",
        )
        ins_layout = insight_frame.body_layout
        ins_layout.setSpacing(10)

        # Formulate insight
        if hwa == 0 and hlp == 0:
            verdict_text = tr("stats.advantage.insight.balanced")
            indicator_tone = TextTone.SECONDARY
        elif thrown == 0 and hwa > 0:
            verdict_text = tr("stats.advantage.insight.clinical")
            indicator_tone = TextTone.RESULT_WIN
        elif thrown >= 2 or (hwa > 0 and (thrown / hwa) >= 0.20):
            verdict_text = trn(
                "stats.advantage.insight.volatile",
                thrown,
                count=thrown,
            )
            indicator_tone = TextTone.BLUNDER
        elif comeback_rate >= 25.0 and hlp >= 3:
            verdict_text = trn(
                "stats.advantage.insight.tenacious",
                comeback_total,
                pct=f"{comeback_rate:.0f}",
                count=comeback_total,
            )
            indicator_tone = TextTone.ACCENT
        else:
            verdict_text = tr(
                "stats.advantage.insight.solid",
                pct=f"{conv_rate:.0f}",
            )
            indicator_tone = TextTone.PRIMARY

        ins_lbl = Label(
            verdict_text,
            role=TextRole.MICRO,
            weight=500,
            tone=(
                TextTone.BLUNDER
                if indicator_tone is TextTone.BLUNDER
                else TextTone.SECONDARY
            ),
            wrap=True,
        )
        ins_layout.addWidget(ins_lbl, stretch=1)

        main_vbox.addWidget(insight_frame)
        self.set_content(self.content_widget)
