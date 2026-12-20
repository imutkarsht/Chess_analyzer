"""
Brilliancy Hall Card.
Executive showcase listing Brilliant (!!) moves played across analyzed games.
Strictly displays moves classified as 'Brilliant' with pagination and interactive game loading.
"""

import os

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    IconLabel,
    Label,
    PaginationBar,
    PaginationSize,
    PaginationState,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.utils.assets import resolve_asset
from src.gui.views.metrics.base_card import MetricCard
from src.i18n import tr, trn


class BrilliancyHallCard(MetricCard):
    """
    Card displaying an interactive list of all Brilliant moves.
    Filters strictly for classification == 'Brilliant' (excluding 'Great').

    Features:
    - Total Brilliancies count badge in header.
    - Uses authentic brilliant.svg icon.
    - Two-line responsive layout preventing text overflow or clipping.
    - Interactive rows that emit move_selected(game_id, move_index) on click.
    - Clean pagination (4 moves per page) with prev/next navigation.
    - Clean empty state when no brilliant moves have occurred.
    """

    move_selected = pyqtSignal(str, int)  # Emits (game_id, move_index)

    PAGE_SIZE = 4

    def __init__(self, parent=None):
        self.stats: dict = {}
        self.pagination_state = PaginationState(page_size=self.PAGE_SIZE)

        self.action_badge = StatusBadge(
            trn("stats.brilliancy.badge", 0, count=0),
            tone="neutral",
        )

        super().__init__(
            tr("stats.card.brilliancy_hall.title"),
            parent=parent,
            min_height=340,
            action_widget=self.action_badge,
        )

    @property
    def current_page(self) -> int:
        return self.pagination_state.page

    @current_page.setter
    def current_page(self, page: int) -> None:
        self.pagination_state.set_page(page)

    def set_stats(self, stats: dict):
        self.stats = stats or {}
        self.current_page = 0
        self._render_view()

    def _render_view(self):
        raw_brilliancies = self.stats.get("brilliancies", [])
        # Strictly filter for classification == 'Brilliant'
        brilliants = [b for b in raw_brilliancies if b.get("classification") == "Brilliant"]
        count = len(brilliants)
        self.pagination_state.set_total_items(count)

        # Update header badge
        badge_text = trn("stats.brilliancy.badge", count, count=count)
        self.action_badge.set_text(badge_text)
        self.action_badge.set_tone("brilliant" if count > 0 else "neutral")
        self.action_badge.set_weight(700 if count > 0 else 600)

        if not brilliants:
            self.show_empty(tr("stats.brilliancy.empty"), stretch=1)
            return

        main_vbox = self.new_content(spacing=8).layout()

        # List container for the current page items
        list_container = QWidget()
        Styles.apply_transparent(list_container, borderless=False)
        list_vbox = QVBoxLayout(list_container)
        list_vbox.setContentsMargins(0, 0, 0, 0)
        list_vbox.setSpacing(8)

        for b in self.pagination_state.slice(brilliants):
            row = self._create_brilliancy_row(b)
            list_vbox.addWidget(row)

        list_vbox.addStretch()
        main_vbox.addWidget(list_container, stretch=1)

        # Pagination Bar
        pagination_bar = PaginationBar(
            self.pagination_state,
            size=PaginationSize.CARD,
            hide_when_single_page=True,
        )
        pagination_bar.page_changed.connect(lambda _page: self._render_view())
        self.btn_prev = pagination_bar.prev_btn
        self.lbl_page = pagination_bar.label
        self.btn_next = pagination_bar.next_btn
        self.pagination_bar = pagination_bar
        main_vbox.addWidget(pagination_bar)

        self.set_content(self.content_widget)

    def _create_brilliancy_row(self, b: dict) -> Card:
        san = b.get("san", "")
        move_num = b.get("move_number", "")
        move_str = f"{move_num}. {san}" if move_num and not san.startswith(str(move_num)) else san

        opp = b.get("opponent", tr("stats.brilliancy.unknown_opponent"))
        elo = b.get("opponent_elo", "")
        opp_str = (
            tr("stats.brilliancy.vs_opponent_elo", opponent=opp, elo=elo)
            if elo
            else tr("stats.brilliancy.vs_opponent", opponent=opp)
        )

        date_str = b.get("date", "")
        opening = b.get("opening_name", "")

        meta_parts = [opp_str]
        if opening:
            meta_parts.append(opening)
        if date_str:
            meta_parts.append(date_str)
        meta_str = " • ".join(meta_parts)

        game_id = b.get("game_id", "")
        ply = b.get("ply")
        if ply is not None:
            # ``ply`` is already the 0-based analysis-board index.
            move_index = max(0, int(ply))
        else:
            m_num = int(move_num) if str(move_num).isdigit() else 1
            user_color = str(b.get("user_color", "white")).lower()
            move_index = (m_num - 1) * 2 if user_color == "white" else (m_num - 1) * 2 + 1

        def on_click():
            if game_id:
                self.move_selected.emit(game_id, move_index)

        row = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(12, 8),
            spacing=12,
            radius=8,
            clickable=True,
            object_name="brilliancy_row",
            tooltip=tr("stats.brilliancy.row_tooltip", move=move_str, meta=meta_str),
            on_click=on_click,
        )
        r_layout = row.body_layout
        r_layout.setSpacing(12)

        # 1. Authentic Brilliant SVG Icon
        icon_path = resolve_asset("brilliant.svg")
        lbl_icon = IconLabel(
            QPixmap(icon_path) if icon_path and os.path.exists(icon_path) else None,
            size=26,
            tone=TextTone.BRILLIANT,
            fallback="!!",
        )
        r_layout.addWidget(lbl_icon)

        # 2. Text Stack (Line 1: Move notation, Line 2: Opponent • Opening • Date)
        text_container = QWidget()
        Styles.apply_transparent(text_container)
        text_layout = QVBoxLayout(text_container)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(2)

        lbl_move = Label(move_str, role=TextRole.BODY_LARGE, weight=700)
        text_layout.addWidget(lbl_move)

        lbl_meta = Label(
            meta_str,
            role=TextRole.MICRO,
            weight=500,
            tone=TextTone.SECONDARY,
        )
        lbl_meta.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        text_layout.addWidget(lbl_meta)

        r_layout.addWidget(text_container, stretch=1)

        # 3. Analyze Action Button
        btn_analyze = Button(
            tr("stats.brilliancy.analyze_btn"),
            ButtonVariant.OUTLINED,
            ButtonSize.XS,
            accent=Styles.COLOR_BRILLIANT,
            tooltip=tr("stats.brilliancy.analyze_tooltip"),
        )
        r_layout.addWidget(btn_analyze)
        btn_analyze.clicked.connect(on_click)

        return row
