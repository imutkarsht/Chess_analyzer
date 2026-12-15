"""
Openings Mastery Card.
Displays top openings with interactive frequency vs win rate sorting,
ECO badges, sub-variation lines, and proportional win/draw/loss stacked bars.
Automatically harmonizes with the global dashboard color filter.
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
    EmptyState,
    Label,
    PaginationBar,
    PaginationSize,
    PaginationState,
    SegmentedBar,
    SegmentedControl,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.tactics_meta import color_label
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn


class OpeningsListCard(MetricCard):
    """
    Enhanced Openings Mastery Card.
    Features:
    - [Most Played | Win Rate] Sorting segmented control in card header.
    - Dynamically adapts to global toolbar color filter (All, White, or Black).
    - ECO badge and opening variation lines.
    - Proportional stacked Win/Draw/Loss distribution bars.
    - Average move accuracy per opening.
    """

    drill_down_requested = pyqtSignal(str, str)  # (category, subcategory)
    PAGE_SIZE = 4

    def __init__(self, parent=None):
        self.stats = {}
        self.current_sort = "played"  # 'played', 'winrate'
        self.pagination_state = PaginationState(page_size=self.PAGE_SIZE)

        # Header Action Widget: Sort Control [Most Played | Win Rate]
        self.sort_control = SegmentedControl(
            options=[
                (tr("stats.openings.sort.played"), "played"),
                (tr("stats.openings.sort.winrate"), "winrate"),
            ],
            value=self.current_sort,
        )
        self.sort_control.valueChanged.connect(self.set_sort)

        super().__init__(
            tr("stats.openings.title.all"),
            parent=parent,
            min_height=380,
            action_widget=self.sort_control,
        )

        # Compatibility aliases for existing callers/tests.
        self.btn_sort_played = self.sort_control.button("played")
        self.btn_sort_winrate = self.sort_control.button("winrate")

    @property
    def current_page(self) -> int:
        return self.pagination_state.page

    @current_page.setter
    def current_page(self, page: int) -> None:
        self.pagination_state.set_page(page)

    def set_sort(self, sort_by: str):
        if self.current_sort == sort_by:
            return
        self.current_sort = sort_by
        self.current_page = 0
        self.sort_control.set_value(sort_by, emit=False)
        self._render_view()

    def set_stats(self, stats: dict):
        self.stats = stats or {}
        self.current_page = 0

        # Update card title dynamically based on active color filter
        active_color = self.stats.get("filter_applied", {}).get("color", "All Colors")
        if hasattr(self, "lbl_title"):
            if active_color == "White":
                self.lbl_title.setText(tr("stats.openings.title.white"))
            elif active_color == "Black":
                self.lbl_title.setText(tr("stats.openings.title.black"))
            else:
                self.lbl_title.setText(tr("stats.openings.title.all"))

        self._render_view()

    def _get_openings_list(self) -> list[dict]:
        detailed = self.stats.get("detailed_openings", {})
        if detailed:
            items = list(detailed.values())
        else:
            # Fallback to legacy openings dict
            legacy_openings = self.stats.get("openings", {})
            legacy_wins = self.stats.get("opening_wins", {})
            items = []
            for name, count in legacy_openings.items():
                w = legacy_wins.get(name, 0)
                wr = (w / count * 100) if count > 0 else 0.0
                items.append(
                    {
                        "name": name,
                        "eco": "",
                        "total": count,
                        "wins": w,
                        "draws": 0,
                        "losses": max(0, count - w),
                        "win_rate": wr,
                        "variations": [],
                        "avg_acc": 0.0,
                    }
                )

        # Sort items
        if self.current_sort == "winrate":
            items.sort(key=lambda x: (x.get("win_rate", 0.0), x.get("total", 0)), reverse=True)
        else:
            items.sort(key=lambda x: (x.get("total", 0), x.get("win_rate", 0.0)), reverse=True)

        return items

    def _render_view(self):
        main_vbox = self.new_content(spacing=8).layout()

        openings_list = self._get_openings_list()
        self.pagination_state.set_total_items(len(openings_list))
        active_color = self.stats.get("filter_applied", {}).get("color", "All Colors")

        # 1. Sub-toolbar: Opening count summary
        sub_bar = QHBoxLayout()
        sub_bar.setContentsMargins(0, 0, 0, 2)

        total_openings = len(openings_list)
        total_games = sum(o.get("total", 0) for o in openings_list)

        if total_openings > 0:
            if active_color == "White":
                summary_text = tr(
                    "stats.openings.summary.white",
                    openings=total_openings,
                    games=total_games,
                )
            elif active_color == "Black":
                summary_text = tr(
                    "stats.openings.summary.black",
                    openings=total_openings,
                    games=total_games,
                )
            else:
                summary_text = tr(
                    "stats.openings.summary.all",
                    openings=total_openings,
                    games=total_games,
                )
        else:
            if active_color == "White":
                summary_text = tr("stats.openings.empty_color.white")
            elif active_color == "Black":
                summary_text = tr("stats.openings.empty_color.black")
            else:
                summary_text = tr("stats.openings.empty_color.all")

        summary_lbl = Label(
            summary_text,
            role=TextRole.MICRO,
            weight=500,
            tone=TextTone.SECONDARY,
        )
        sub_bar.addWidget(summary_lbl)
        sub_bar.addStretch()
        main_vbox.addLayout(sub_bar)

        if not openings_list:
            main_vbox.addWidget(
                EmptyState(tr("stats.openings.empty_body")), stretch=1
            )
            self.set_content(self.content_widget)
            return

        # 2. Paginated List of Openings
        items_container = QWidget()
        Styles.apply_transparent(items_container, borderless=False)
        items_vbox = QVBoxLayout(items_container)
        items_vbox.setContentsMargins(0, 0, 0, 0)
        items_vbox.setSpacing(8)

        show_color_tag = active_color not in ("White", "Black")

        for item in self.pagination_state.slice(openings_list):
            row_card = self._create_opening_row(item, show_color_tag=show_color_tag)
            items_vbox.addWidget(row_card)

        items_vbox.addStretch()
        main_vbox.addWidget(items_container, stretch=1)

        # 3. Pagination Bar
        pagination_bar = PaginationBar(
            self.pagination_state,
            size=PaginationSize.CARD,
            hide_when_single_page=True,
        )
        pagination_bar.page_changed.connect(lambda _page: self._render_view())
        self.btn_prev_page = pagination_bar.prev_btn
        self.lbl_page_info = pagination_bar.label
        self.btn_next_page = pagination_bar.next_btn
        self.pagination_bar = pagination_bar
        main_vbox.addWidget(pagination_bar)

        self.set_content(self.content_widget)

    def _create_opening_row(self, item: dict, show_color_tag: bool = False) -> Card:
        """Creates an individual opening card row with stacked W/D/L bar."""
        name = item.get("name", tr("stats.openings.unknown_name"))
        eco = item.get("eco", "")
        total = item.get("total", 1)
        wins = item.get("wins", 0)
        draws = item.get("draws", 0)
        losses = item.get("losses", max(0, total - wins - draws))
        win_rate = item.get("win_rate", 0.0)
        avg_acc = item.get("avg_acc", 0.0)
        variations = item.get("variations", [])
        as_white = item.get("as_white", 0)
        as_black = item.get("as_black", 0)

        # Color rating for win rate
        if win_rate >= 60.0:
            wr_tone = TextTone.BEST
        elif win_rate >= 45.0:
            wr_tone = TextTone.PRIMARY
        else:
            wr_tone = TextTone.BLUNDER

        card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(12, 10),
            spacing=6,
            radius=8,
            clickable=True,
            object_name="opening_item",
            tooltip=tr("stats.openings.row_tooltip", name=name),
            on_click=lambda op_name=name: self.drill_down_requested.emit("openings", op_name),
        )
        c_layout = card.body_layout
        c_layout.setSpacing(6)

        # Line 1: [ECO] Opening Name [Side]  --  Win Rate % (Games)
        line1 = QHBoxLayout()
        line1.setContentsMargins(0, 0, 0, 0)
        line1.setSpacing(8)

        # ECO Badge
        if eco:
            eco_badge = StatusBadge(
                eco,
                "neutral",
                font_size=11,
                weight=700,
                padding="1px 5px",
                radius=4,
            )
            line1.addWidget(eco_badge)

        name_lbl = Label(name, role=TextRole.BODY, weight=700)
        name_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        name_lbl.setToolTip(tr("stats.openings.row_tooltip", name=name))
        line1.addWidget(name_lbl)

        # Subtle Side Badge (if in All view)
        if show_color_tag:
            side_text = (
                color_label("white")
                if as_white > 0 and as_black == 0
                else (
                    color_label("black")
                    if as_black > 0 and as_white == 0
                    else tr("stats.openings.side.both")
                )
            )
            side_badge = StatusBadge(
                side_text,
                "neutral",
                font_size=10,
                weight=600,
                padding="0px 4px",
                radius=3,
            )
            line1.addWidget(side_badge)

        line1.addStretch()

        # Win Rate text
        wr_lbl = Label(
            tr("stats.openings.win_rate", pct=f"{win_rate:.0f}"),
            role=TextRole.CAPTION,
            weight=700,
            tone=wr_tone,
        )
        line1.addWidget(wr_lbl)

        games_lbl = Label(
            trn("stats.openings.games_count", total, count=total),
            role=TextRole.MICRO,
            weight=500,
            tone=TextTone.SECONDARY,
        )
        line1.addWidget(games_lbl)

        c_layout.addLayout(line1)

        # Line 2: Sub-variations (if present)
        if variations:
            var_text = " • ".join(variations[:2])
            if len(variations) > 2:
                var_text += " " + tr(
                    "stats.openings.more_variations", count=len(variations) - 2
                )
            var_lbl = Label(var_text, role=TextRole.MICRO, tone=TextTone.MUTED)
            var_lbl.setToolTip(" • ".join(variations))
            c_layout.addWidget(var_lbl)

        # Line 3: Proportional Stacked Bar [ Green Wins | Gray Draws | Red Losses ]
        segments = []
        if total > 0:
            if wins > 0:
                segments.append(
                    (
                        max(1, int(wins * 100 / total)),
                        Styles.COLOR_BEST,
                        tr(
                            "stats.openings.bar.wins",
                            count=wins,
                            pct=f"{wins / total * 100:.0f}",
                        ),
                    )
                )
            if draws > 0:
                segments.append(
                    (
                        max(1, int(draws * 100 / total)),
                        Styles.COLOR_BORDER,
                        tr(
                            "stats.openings.bar.draws",
                            count=draws,
                            pct=f"{draws / total * 100:.0f}",
                        ),
                    )
                )
            if losses > 0:
                segments.append(
                    (
                        max(1, int(losses * 100 / total)),
                        Styles.COLOR_BLUNDER,
                        tr(
                            "stats.openings.bar.losses",
                            count=losses,
                            pct=f"{losses / total * 100:.0f}",
                        ),
                    )
                )

        c_layout.addWidget(
            SegmentedBar(
                segments,
                height=6,
                radius=3,
                segment_radius=2,
                spacing=1,
                track_color=Styles.COLOR_SURFACE,
            )
        )

        # Line 4: Breakdown Strip: "XW • YD • ZL" and "Avg Acc: XX.X%"
        line4 = QHBoxLayout()
        line4.setContentsMargins(0, 0, 0, 0)

        record_parts = []
        if wins > 0:
            record_parts.append(tr("stats.openings.record.wins", count=wins))
        if draws > 0:
            record_parts.append(tr("stats.openings.record.draws", count=draws))
        if losses > 0:
            record_parts.append(tr("stats.openings.record.losses", count=losses))
        record_str = (
            " · ".join(record_parts)
            if record_parts
            else tr("stats.openings.record.zero")
        )

        rec_lbl = Label(
            record_str,
            role=TextRole.MICRO,
            weight=600,
            tone=TextTone.SECONDARY,
        )
        line4.addWidget(rec_lbl)

        if avg_acc > 0:
            dot_lbl = Label(
                "•",
                role=TextRole.MICRO,
                size=10,
                tone=TextTone.MUTED,
            )
            line4.addWidget(dot_lbl)

            acc_lbl = Label(
                tr("stats.openings.avg_accuracy", pct=f"{avg_acc:.1f}"),
                role=TextRole.MICRO,
                weight=500,
                tone=TextTone.SECONDARY,
            )
            line4.addWidget(acc_lbl)

        line4.addStretch()
        c_layout.addLayout(line4)

        return card
