"""
Tactical Themes and Motifs Card.
Displays clean, executive breakdown of tactical patterns executed across games:
Forks, Pins, Skewers, Discovered Attacks, Sacrifices, and Back-Rank Infiltrations.
Zero nested box clutter, ranked distribution bars, and DRY telemetry.
"""

from __future__ import annotations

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
    IconLabel,
    Label,
    MiniBar,
    SegmentedBar,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.tactics_meta import TACTICAL_MOTIF_KEYS, motif_meta
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn


class TacticalThemesCard(MetricCard):
    """
    Card displaying player tactical motif execution:
    - Executive summary strip: Total tactics found, motifs per game, top tactical weapon.
    - Proportional tactical distribution ribbon.
    - Ranked arsenal breakdown list sorted by frequency (no nested box frames).
    """

    drill_down_requested = pyqtSignal(str, str)  # (category, subcategory)

    def __init__(self, parent=None):
        self.stats: dict = {}

        self.action_badge = StatusBadge(tr("stats.tactics.badge"), tone="neutral")

        super().__init__(
            tr("stats.tactics.title"),
            parent=parent,
            min_height=340,
            action_widget=self.action_badge,
        )

    def _render_view(self):
        # Only patterns with a tactical entry belong on this card. In
        # particular, hanging pieces are a material win handled by the
        # piece-safety card, not a tactical motif.
        themes = {
            key: count
            for key, count in (self.stats.get("tactical_themes") or {}).items()
            if key in TACTICAL_MOTIF_KEYS
        }
        total_games = self.stats.get("total", 0)
        total_tactics = sum(themes.values())

        if total_games == 0 or total_tactics == 0:
            self.show_empty(
                tr("stats.tactics.empty_no_motifs")
                if total_games > 0
                else tr("stats.tactics.empty_no_games")
            )
            return

        main_vbox = self.new_content(spacing=14).layout()

        # Rank only motifs that actually occurred; zero-count rows add noise.
        sorted_motifs = sorted(
            (key for key in TACTICAL_MOTIF_KEYS if themes.get(key, 0) > 0),
            key=lambda k: themes.get(k, 0),
            reverse=True,
        )
        top_motif_key = sorted_motifs[0]
        top_count = themes.get(top_motif_key, 0)
        top_meta = motif_meta(top_motif_key)
        top_name, top_icon = top_meta.label, top_meta.icon
        top_share = (top_count / total_tactics * 100) if total_tactics > 0 else 0.0
        tpg = (total_tactics / total_games) if total_games > 0 else 0.0

        # ═══════════════════════════════════════════════════════════════
        #  1. HERO SUMMARY STRIP (Clean, Open, Unboxed)
        # ═══════════════════════════════════════════════════════════════
        hero_strip = QWidget()
        Styles.apply_transparent(hero_strip, borderless=False)
        h_layout = QHBoxLayout(hero_strip)
        h_layout.setContentsMargins(0, 2, 0, 2)
        h_layout.setSpacing(16)

        # Left: Total tactics count + per game pace
        left_box = QVBoxLayout()
        left_box.setSpacing(2)

        l_stat_row = QHBoxLayout()
        l_stat_row.setSpacing(6)
        l_stat_row.setAlignment(Qt.AlignmentFlag.AlignLeft)

        lbl_tot_val = Label(
            str(total_tactics),
            role=TextRole.STAT,
            size=24,
            weight=800,
        )
        lbl_tot_val.setCursor(Qt.CursorShape.PointingHandCursor)
        lbl_tot_val.setToolTip(tr("stats.tactics.total_tooltip"))
        lbl_tot_val.mousePressEvent = lambda e: self.drill_down_requested.emit(
            "tactical_themes", "all"
        )
        l_stat_row.addWidget(lbl_tot_val)

        lbl_tot_title = Label(tr("stats.tactics.executed_label"), role=TextRole.BODY, weight=600)
        l_stat_row.addWidget(lbl_tot_title)
        left_box.addLayout(l_stat_row)

        lbl_tot_sub = Label(
            trn(
                "stats.tactics.pace_subtitle",
                total_games,
                per_game=f"{tpg:.1f}",
                games=total_games,
            ),
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        left_box.addWidget(lbl_tot_sub)
        h_layout.addLayout(left_box)

        h_layout.addStretch()

        # Right: Top Weapon Badge
        right_box = QVBoxLayout()
        right_box.setSpacing(2)
        right_box.setAlignment(Qt.AlignmentFlag.AlignRight)

        top_pill = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(8, 4),
            spacing=6,
            radius=6,
            object_name="TacticsTopPill",
        )
        tp_layout = top_pill.body_layout
        tp_layout.setSpacing(6)

        tp_layout.addWidget(IconLabel(top_icon, size=13, tone=TextTone.BEST))

        lbl_weapon = Label(
            tr(
                "stats.tactics.top_weapon",
                name=top_name,
                pct=f"{top_share:.0f}",
            ),
            role=TextRole.CAPTION,
            weight=600,
        )
        tp_layout.addWidget(lbl_weapon)
        right_box.addWidget(top_pill, alignment=Qt.AlignmentFlag.AlignRight)

        lbl_weapon_sub = Label(
            tr(
                "stats.tactics.top_weapon_sub",
                count=top_count,
                total=total_tactics,
            ),
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        right_box.addWidget(lbl_weapon_sub, alignment=Qt.AlignmentFlag.AlignRight)

        h_layout.addLayout(right_box)
        main_vbox.addWidget(hero_strip)

        # ═══════════════════════════════════════════════════════════════
        #  2. PROPORTIONAL DISTRIBUTION RIBBON (Multi-Segmented Bar)
        # ═══════════════════════════════════════════════════════════════
        segments = []
        for key in sorted_motifs:
            cnt = themes.get(key, 0)
            pct = cnt / total_tactics * 100
            meta = motif_meta(key)
            seg_color = getattr(Styles, meta.color_attr, Styles.COLOR_ACCENT)
            segments.append(
                (
                    max(1, int(pct * 10)),
                    seg_color,
                    trn(
                        "stats.tactics.segment_tooltip",
                        cnt,
                        name=meta.label,
                        count=cnt,
                        pct=f"{pct:.1f}",
                    ),
                )
            )

        main_vbox.addWidget(
            SegmentedBar(
                segments,
                height=8,
                radius=4,
                segment_radius=2,
                spacing=1,
                track_color=Styles.COLOR_SURFACE_LIGHT,
            )
        )

        # ═══════════════════════════════════════════════════════════════
        #  3. RANKED ARSENAL LIST (Clean, Open Rows with Proportional Bars)
        # ═══════════════════════════════════════════════════════════════
        list_container = QWidget()
        list_container.setObjectName("tactics_list_container")
        Styles.apply_transparent(list_container, borderless=False)
        list_layout = QVBoxLayout(list_container)
        list_layout.setContentsMargins(0, 4, 0, 0)
        list_layout.setSpacing(4)

        for rank_idx, key in enumerate(sorted_motifs, start=1):
            meta = motif_meta(key)
            name, icon_name, desc, color_attr = (
                meta.label,
                meta.icon,
                meta.description,
                meta.color_attr,
            )
            cnt = themes.get(key, 0)
            pct = (cnt / total_tactics * 100) if total_tactics > 0 else 0.0
            theme_color = getattr(Styles, color_attr, Styles.COLOR_BEST)

            row = Card(
                variant=CardVariant.GHOST,
                size=CardSize.COMPACT,
                orientation="horizontal",
                padding=(6, 4),
                spacing=10,
                radius=6,
                clickable=True,
                object_name="TacticsRow",
                tooltip=trn(
                    "stats.tactics.row_tooltip",
                    cnt,
                    name=name,
                    description=desc,
                    count=cnt,
                    pct=f"{pct:.1f}",
                ),
                on_click=lambda k=key: self.drill_down_requested.emit("tactical_themes", k),
            )
            row_l = row.body_layout
            row_l.setSpacing(10)

            # Rank
            lbl_rank = Label(
                f"{rank_idx}.",
                role=TextRole.MICRO,
                weight=600,
                tone=TextTone.MUTED,
            )
            lbl_rank.setFixedWidth(16)
            row_l.addWidget(lbl_rank)

            # Icon
            row_l.addWidget(IconLabel(icon_name, size=16, color=theme_color))

            # Name
            lbl_name = Label(name, role=TextRole.CAPTION, weight=600)
            lbl_name.setFixedWidth(130)
            row_l.addWidget(lbl_name)

            # Proportional bar
            row_l.addWidget(
                MiniBar(
                    int(pct),
                    theme_color,
                    height=6,
                    radius=3,
                    track_color=Styles.COLOR_SURFACE_LIGHT,
                )
            )

            # Strikes count
            lbl_cnt = Label(
                trn("stats.tactics.strike_count", cnt, count=cnt),
                role=TextRole.CAPTION,
                weight=700,
            )
            lbl_cnt.setFixedWidth(70)
            lbl_cnt.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row_l.addWidget(lbl_cnt)

            # Percentage
            lbl_pct = Label(
                f"{pct:.1f}%",
                role=TextRole.MICRO,
                weight=500,
                tone=TextTone.SECONDARY,
            )
            lbl_pct.setFixedWidth(46)
            lbl_pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            row_l.addWidget(lbl_pct)

            list_layout.addWidget(row)

        main_vbox.addWidget(list_container)
        self.set_content(self.content_widget)
