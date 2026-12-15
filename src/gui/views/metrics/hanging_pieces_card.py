"""
Hanging Pieces and Board Awareness Card.
Visualizes defensive vulnerabilities (dropped pieces & blunders) alongside
tactical vigilance (capitalization on opponent free pieces).
Structured dual-pillar layout with zero duplication and zero cryptic fractions.
"""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
)

from src.gui.components import (
    Card,
    CardSize,
    CardVariant,
    IconLabel,
    Label,
    MiniBar,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.tactics_meta import piece_label
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn


class HangingPiecesCard(MetricCard):
    """
    Card visualizing piece safety and tactical awareness:
    - Left Pillar: Defensive Leaks (Pieces dropped by user, blunders caused, worst piece blindspots).
    - Right Pillar: Tactical Vigilance (Capitalization rate on opponent free pieces, integrated progress bar).
    """

    drill_down_requested = pyqtSignal(str, str)  # (category, subcategory)

    PIECE_ICONS: dict[str, str] = {
        "pawn": "chess-pawn",
        "knight": "chess-knight",
        "bishop": "chess-bishop",
        "rook": "chess-rook",
        "queen": "chess-queen",
    }

    def __init__(self, parent=None):
        self.stats: dict = {}

        self.action_badge = StatusBadge(tr("stats.hanging.badge"), tone="neutral")

        super().__init__(
            tr("stats.hanging.title"),
            parent=parent,
            min_height=320,
            action_widget=self.action_badge,
        )

    def _render_view(self):
        h_stats = self.stats.get("hanging_stats", {})
        total_games = self.stats.get("total", 0)

        total_hung = h_stats.get("total_hung", 0)
        hanging_blunders = h_stats.get("hanging_blunders", 0)
        by_piece = h_stats.get("by_piece", {})

        opp_captured = h_stats.get("opponent_hanging_captured", 0)
        opp_missed = h_stats.get("opponent_hanging_missed", 0)
        captured_by_piece = h_stats.get("captured_by_piece", {})

        if total_games == 0:
            self.show_empty(tr("stats.hanging.empty"))
            return

        main_vbox = self.new_content(spacing=12).layout()
        pillars_row = QHBoxLayout()
        pillars_row.setSpacing(14)

        hung_per_game = (total_hung / total_games) if total_games > 0 else 0.0
        hung_sub = (
            trn(
                "stats.hanging.leaks.subtitle_per_game",
                hanging_blunders,
                per_game=f"{hung_per_game:.1f}",
                blunders=hanging_blunders,
            )
            if total_games > 1
            else trn(
                "stats.hanging.leaks.subtitle",
                hanging_blunders,
                blunders=hanging_blunders,
            )
        )

        pillars_row.addWidget(
            self._build_piece_pillar(
                object_name="leak_pillar",
                title=tr("stats.hanging.leaks.title"),
                icon_name="shield-alt",
                icon_color=Styles.COLOR_BLUNDER if total_hung > 0 else Styles.COLOR_BEST,
                hero_text=tr("stats.hanging.leaks.hero", count=total_hung),
                hero_tooltip=tr("stats.hanging.leaks.hero_tooltip"),
                hero_color=Styles.COLOR_TEXT_PRIMARY,
                hero_category="hung_pieces",
                hero_subtitle=hung_sub,
                section_title=tr("stats.hanging.leaks.section"),
                piece_counts=by_piece,
                share_total=total_hung,
                bar_color=Styles.COLOR_BLUNDER,
                row_category="hung_pieces",
                row_tooltip_builder=lambda count, name: tr(
                    "stats.hanging.leaks.row_tooltip", count=count, name=name
                ),
            )
        )

        total_opp_hanging = opp_captured + opp_missed
        cap_rate = (opp_captured / total_opp_hanging * 100) if total_opp_hanging > 0 else 0.0
        bar_pct_color = (
            Styles.COLOR_BEST
            if cap_rate >= 70
            else (Styles.COLOR_GOOD if cap_rate >= 50 else Styles.COLOR_INACCURACY)
        )
        vig_sub = (
            tr(
                "stats.hanging.vigilance.subtitle",
                captured=opp_captured,
                total=total_opp_hanging,
                missed=opp_missed,
            )
            if total_opp_hanging > 0
            else tr("stats.hanging.vigilance.empty_subtitle")
        )

        pillars_row.addWidget(
            self._build_piece_pillar(
                object_name="vigilance_pillar",
                title=tr("stats.hanging.vigilance.title"),
                icon_name="crosshairs",
                icon_color=Styles.COLOR_BEST,
                hero_text=(
                    tr("stats.hanging.vigilance.hero", pct=f"{cap_rate:.0f}")
                    if total_opp_hanging > 0
                    else tr("stats.common.na")
                ),
                hero_tooltip=tr("stats.hanging.vigilance.hero_tooltip"),
                hero_color=(
                    bar_pct_color if total_opp_hanging > 0 else Styles.COLOR_TEXT_PRIMARY
                ),
                hero_category="opp_captured",
                hero_subtitle=vig_sub,
                section_title=tr("stats.hanging.vigilance.section"),
                piece_counts=captured_by_piece,
                share_total=opp_captured,
                bar_color=Styles.COLOR_BEST,
                row_category="opp_captured",
                row_tooltip_builder=lambda count, name: tr(
                    "stats.hanging.vigilance.row_tooltip", count=count, name=name
                ),
                hero_bar=(
                    int(cap_rate),
                    bar_pct_color if total_opp_hanging > 0 else "transparent",
                ),
            )
        )

        main_vbox.addLayout(pillars_row)
        self.set_content(self.content_widget)

    def _build_piece_pillar(
        self,
        *,
        object_name: str,
        title: str,
        icon_name: str,
        icon_color: str,
        hero_text: str,
        hero_tooltip: str,
        hero_color: str,
        hero_category: str,
        hero_subtitle: str,
        section_title: str,
        piece_counts: dict[str, int],
        share_total: int,
        bar_color: str,
        row_category: str,
        row_tooltip_builder: Callable[[int, str], str],
        hero_bar: tuple[int, str] | None = None,
    ) -> Card:
        pillar = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.SM,
            padding=(14, 12),
            spacing=8,
            radius=8,
            object_name=object_name,
        )
        layout = pillar.body_layout
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        header.addWidget(IconLabel(icon_name, size=14, color=icon_color))

        title_lbl = Label(
            title,
            role=TextRole.MICRO,
            weight=700,
            tone=TextTone.SECONDARY,
        )
        header.addWidget(title_lbl)
        header.addStretch()
        layout.addLayout(header)

        hero = Label(
            hero_text,
            role=TextRole.STAT,
            size=22,
            weight=800,
            tone=Styles.get_tone_for_color(hero_color),
        )
        hero.setCursor(Qt.CursorShape.PointingHandCursor)
        hero.setToolTip(hero_tooltip)
        hero.mousePressEvent = lambda _event: self.drill_down_requested.emit(
            hero_category, "all"
        )
        layout.addWidget(hero)

        subtitle = Label(
            hero_subtitle,
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        layout.addWidget(subtitle)

        if hero_bar is not None:
            value, chunk_color = hero_bar
            layout.addWidget(
                MiniBar(value, chunk_color, height=5, radius=2)
            )

        divider = QFrame()
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background-color: {Styles.COLOR_BORDER}; margin: 2px 0;")
        layout.addWidget(divider)

        section_lbl = Label(
            section_title,
            role=TextRole.MICRO,
            size=10,
            weight=700,
            tone=TextTone.MUTED,
        )
        layout.addWidget(section_lbl)

        piece_list = QVBoxLayout()
        piece_list.setSpacing(5)
        sorted_pieces = sorted(
            self.PIECE_ICONS.keys(),
            key=lambda piece: piece_counts.get(piece, 0),
            reverse=True,
        )
        for piece_key in sorted_pieces:
            piece_icon = self.PIECE_ICONS[piece_key]
            piece_name = piece_label(piece_key)
            count = piece_counts.get(piece_key, 0)
            share = (count / share_total * 100) if share_total > 0 else 0.0
            piece_list.addWidget(
                self._create_piece_row(
                    icon_name=piece_icon,
                    piece_name=piece_name,
                    count=count,
                    share=share,
                    bar_color=bar_color,
                    category=row_category,
                    piece_key=piece_key,
                    tooltip=row_tooltip_builder(count, piece_name),
                )
            )
        layout.addLayout(piece_list)
        return pillar

    def _create_piece_row(
        self,
        *,
        icon_name: str,
        piece_name: str,
        count: int,
        share: float,
        bar_color: str,
        category: str,
        piece_key: str,
        tooltip: str,
    ) -> Card:
        row = Card(
            variant=CardVariant.GHOST,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(4, 2),
            spacing=6,
            radius=4,
            clickable=True,
            object_name="HangingPieceRow",
            tooltip=tooltip,
            on_click=lambda key=piece_key: self.drill_down_requested.emit(category, key),
        )
        row_layout = row.body_layout
        row_layout.setSpacing(6)

        row_layout.addWidget(IconLabel(icon_name, size=12, tone=TextTone.SECONDARY))

        name_lbl = Label(piece_name, role=TextRole.MICRO, weight=600)
        name_lbl.setFixedWidth(60)
        row_layout.addWidget(name_lbl)

        row_layout.addWidget(
            MiniBar(
                int(share),
                bar_color if count > 0 else "transparent",
                height=4,
                radius=2,
            )
        )

        count_lbl = Label(
            f"{count}",
            role=TextRole.MICRO,
            weight=700,
            tone=TextTone.PRIMARY if count > 0 else TextTone.MUTED,
        )
        count_lbl.setFixedWidth(24)
        count_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        row_layout.addWidget(count_lbl)
        return row
