# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn hub: Apple-HIG-inspired centered workspace with live activity."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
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
    ElidedLabel,
    IconLabel,
    Label,
    MiniBar,
    SegmentedControl,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.gui.styles import Styles
from src.gui.tactics_meta import motif_meta
from src.gui.views.play.clock_controller import format_clock_ms
from src.gui.views.play.puzzle_panel import theme_label
from src.i18n import tr

_THEME_GRID_COLS = 3
_THEME_GRID_MAX = 9
_THEME_ICON_OVERRIDES: dict[str, str] = {
    "defensive_move": "shield-alt",
    "endgame": "chess",
    "rook_endgame": "chess-rook",
    "pawn_endgame": "chess-pawn",
    "mate_in_1": "chess-king",
    "mate_in_2": "chess-king",
    "mate_in_3": "chess-king",
}


def _theme_icon(key: str) -> str:
    return _THEME_ICON_OVERRIDES.get(key) or motif_meta(key).icon


def _row_divider() -> QFrame:
    line = QFrame()
    line.setFrameShape(QFrame.Shape.HLine)
    line.setFixedHeight(1)
    line.setStyleSheet(Styles.get_divider_style())
    return line


class PlayHub(QWidget):
    """Landing workspace for Play vs Engine, Retry Mistakes, and Puzzles."""

    play_engine_requested = pyqtSignal()
    retry_mistakes_requested = pyqtSignal()
    retry_game_requested = pyqtSignal(str)  # game_id
    puzzles_requested = pyqtSignal()
    puzzle_theme_requested = pyqtSignal(str)  # theme key
    resume_session_requested = pyqtSignal(str)
    dismiss_session_requested = pyqtSignal(str)
    open_engine_history_requested = pyqtSignal()
    open_game_requested = pyqtSignal(str)  # game_id

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Shared header bar matching Analysis / History / Metrics / Play sub-pages
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(24, 12, 24, 12)
        header_layout.setSpacing(12)
        header_layout.addWidget(
            Label(tr("play.hub.title"), role=TextRole.PAGE_TITLE)
        )
        header_layout.addWidget(
            Label(
                tr("play.hub.subtitle"),
                role=TextRole.BODY,
                tone=TextTone.SECONDARY,
            ),
            0,
            Qt.AlignmentFlag.AlignVCenter,
        )
        header_layout.addStretch(1)
        outer.addWidget(header_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        Styles.apply_transparent(scroll)

        # Full-width workspace aligned flush with header bar (matches Stats/History/Explorer).
        scroll_body = QWidget()
        Styles.apply_background(scroll_body)
        root = QVBoxLayout(scroll_body)
        root.setContentsMargins(24, 20, 24, 32)
        root.setSpacing(24)

        # 1. Three balanced mode cards with generous internal padding
        cards_row = QHBoxLayout()
        cards_row.setSpacing(16)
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
                size=CardSize.LG,
                clickable=True,
                hoverable=True,
            )
            cl = card.body_layout
            cl.setSpacing(12)

            cl.addWidget(IconLabel(icon_name, size=24, tone=TextTone.ACCENT))
            text_col = QVBoxLayout()
            text_col.setSpacing(4)
            text_col.addWidget(
                Label(title, role=TextRole.SUBHEADING, weight=700)
            )
            text_col.addWidget(
                Label(
                    subtitle,
                    role=TextRole.CAPTION,
                    tone=TextTone.SECONDARY,
                    wrap=True,
                )
            )
            cl.addLayout(text_col)
            cl.addSpacing(4)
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

        # 3. Clean KPI strip (value-first vertical hierarchy with concise sub-lines)
        self._stat_values: dict[str, Label] = {}
        self._stat_subs: dict[str, Label] = {}
        stats_row = QHBoxLayout()
        stats_row.setSpacing(16)
        for key, label_text in (
            ("record", tr("play.hub.stat.record")),
            ("mistakes", tr("play.hub.stat.mistakes")),
            ("puzzles", tr("play.hub.stat.puzzles")),
            ("accuracy", tr("play.hub.stat.accuracy")),
        ):
            sc = Card(variant=CardVariant.SUBTLE, size=CardSize.MD)
            sc.body_layout.setSpacing(3)
            val_lbl = Label("—", role=TextRole.PAGE_TITLE, weight=700)
            self._stat_values[key] = val_lbl
            sc.body_layout.addWidget(val_lbl)
            sc.body_layout.addWidget(
                Label(label_text, role=TextRole.CAPTION, tone=TextTone.SECONDARY)
            )
            sub_lbl = Label("", role=TextRole.MICRO, tone=TextTone.MUTED)
            sub_lbl.hide()
            self._stat_subs[key] = sub_lbl
            sc.body_layout.addWidget(sub_lbl)
            stats_row.addWidget(sc, 1)
        root.addLayout(stats_row)

        # 4. Two-column live activity workspace with generous breathing room
        activity_row = QHBoxLayout()
        activity_row.setSpacing(20)

        # Left (~58%): Ready to Practice (recent analyzed games + Practiced toggle)
        self._analyzed_games: list[dict] = []
        self._game_progress: dict[str, dict[str, int]] = {}
        left_col = QVBoxLayout()
        left_col.setSpacing(10)
        practice_hdr = QHBoxLayout()
        practice_hdr.setSpacing(8)
        practice_hdr.addWidget(
            Label(
                tr("play.hub.section.practice_games"),
                role=TextRole.SUBHEADING,
                weight=700,
            )
        )
        practice_hdr.addStretch(1)
        self.practice_filter = SegmentedControl(
            [
                (tr("play.hub.filter.pending"), "pending"),
                (tr("play.hub.filter.practiced"), "practiced"),
            ],
            value="pending",
            size=ButtonSize.SM,
        )
        self.practice_filter.valueChanged.connect(
            lambda _v: self._render_practice_list()
        )
        practice_hdr.addWidget(self.practice_filter)
        left_col.addLayout(practice_hdr)
        self._practice_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        self._practice_layout = self._practice_card.body_layout
        self._practice_layout.setSpacing(12)
        left_col.addWidget(self._practice_card)

        left_col.addStretch(1)
        activity_row.addLayout(left_col, 3)

        # Right (~40%): Jump Back In + Recent Engine Matches + Record by Strength
        right_col = QVBoxLayout()
        right_col.setSpacing(22)

        jbi_box = QVBoxLayout()
        jbi_box.setSpacing(10)
        jbi_box.addWidget(
            Label(tr("play.hub.jump_back_in"), role=TextRole.SUBHEADING, weight=700)
        )
        self._jbi_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        self._jbi_layout = self._jbi_card.body_layout
        self._jbi_layout.setSpacing(12)
        jbi_box.addWidget(self._jbi_card)
        right_col.addLayout(jbi_box)

        eng_box = QVBoxLayout()
        eng_box.setSpacing(10)
        eng_hdr = QHBoxLayout()
        eng_hdr.setSpacing(8)
        eng_hdr.addWidget(
            Label(
                tr("play.hub.section.engine_matches"),
                role=TextRole.SUBHEADING,
                weight=700,
            )
        )
        eng_hdr.addStretch(1)
        self._btn_view_engine_history = Button(
            tr("play.hub.action.view_all"),
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            on_click=self.open_engine_history_requested.emit,
        )
        self._btn_view_engine_history.hide()
        eng_hdr.addWidget(self._btn_view_engine_history)
        eng_box.addLayout(eng_hdr)
        self._engine_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        self._engine_layout = self._engine_card.body_layout
        self._engine_layout.setSpacing(12)
        eng_box.addWidget(self._engine_card)
        right_col.addLayout(eng_box)

        self._elo_box = QWidget()
        elo_box_layout = QVBoxLayout(self._elo_box)
        elo_box_layout.setContentsMargins(0, 0, 0, 0)
        elo_box_layout.setSpacing(10)
        elo_box_layout.addWidget(
            Label(
                tr("play.hub.section.elo_record"),
                role=TextRole.SUBHEADING,
                weight=700,
            )
        )
        self._elo_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        self._elo_layout = self._elo_card.body_layout
        self._elo_layout.setSpacing(10)
        elo_box_layout.addWidget(self._elo_card)
        self._elo_box.hide()
        right_col.addWidget(self._elo_box)

        right_col.addStretch(1)
        activity_row.addLayout(right_col, 2)
        root.addLayout(activity_row)

        # 5. Full-width Puzzle Themes tile grid (replaces nested pill buttons)
        themes_section = QVBoxLayout()
        themes_section.setSpacing(12)
        themes_hdr = QHBoxLayout()
        themes_hdr.setSpacing(8)
        themes_hdr.addWidget(
            Label(
                tr("play.hub.section.puzzle_themes"),
                role=TextRole.SUBHEADING,
                weight=700,
            )
        )
        self._puzzles_ready_badge = StatusBadge(
            "", tone="neutral", size=BadgeSize.SM, mono=True
        )
        self._puzzles_ready_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._puzzles_ready_badge.hide()
        themes_hdr.addWidget(self._puzzles_ready_badge)
        themes_hdr.addStretch(1)
        themes_section.addLayout(themes_hdr)

        self._themes_empty_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        empty_theme_row = QHBoxLayout()
        empty_theme_row.setSpacing(12)
        empty_theme_row.addWidget(IconLabel("puzzle-piece", size=18, tone=TextTone.MUTED))
        empty_theme_row.addWidget(
            Label(
                tr("play.hub.empty_puzzle_themes"),
                role=TextRole.BODY,
                tone=TextTone.SECONDARY,
                wrap=True,
            ),
            1,
        )
        self._themes_empty_card.body_layout.addLayout(empty_theme_row)
        themes_section.addWidget(self._themes_empty_card)

        self._themes_host = QWidget()
        Styles.apply_transparent(self._themes_host)
        self._themes_grid = QGridLayout(self._themes_host)
        self._themes_grid.setContentsMargins(0, 0, 0, 0)
        self._themes_grid.setHorizontalSpacing(14)
        self._themes_grid.setVerticalSpacing(14)
        for col in range(_THEME_GRID_COLS):
            self._themes_grid.setColumnStretch(col, 1)
        self._theme_cards: list[Card] = []
        self._themes_host.hide()
        themes_section.addWidget(self._themes_host)
        root.addLayout(themes_section)

        root.addStretch(1)
        scroll.setWidget(scroll_body)
        outer.addWidget(scroll, 1)

    def set_stats(
        self,
        *,
        record: str | None = None,
        record_sub: str | None = None,
        mistakes: str | None = None,
        mistakes_sub: str | None = None,
        puzzles: str | None = None,
        puzzles_sub: str | None = None,
        accuracy: str | None = None,
        accuracy_sub: str | None = None,
    ) -> None:
        if record is not None:
            self._stat_values["record"].setText(record)
        if mistakes is not None:
            self._stat_values["mistakes"].setText(mistakes)
        if puzzles is not None:
            self._stat_values["puzzles"].setText(puzzles)
        if accuracy is not None:
            self._stat_values["accuracy"].setText(accuracy)
        for key, sub in (
            ("record", record_sub),
            ("mistakes", mistakes_sub),
            ("puzzles", puzzles_sub),
            ("accuracy", accuracy_sub),
        ):
            if sub is None:
                continue
            lbl = self._stat_subs[key]
            lbl.setText(sub)
            lbl.setVisible(bool(sub))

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
                    wrap=True,
                ),
                1,
            )
            self._jbi_layout.addLayout(empty_row)
            return

        for summary in summaries:
            row = QHBoxLayout()
            row.setSpacing(12)
            row.addWidget(IconLabel("chess", size=18, tone=TextTone.ACCENT))
            info = QVBoxLayout()
            info.setSpacing(2)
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
            info.addWidget(Label(meta, role=TextRole.CAPTION, tone=TextTone.SECONDARY))
            row.addLayout(info, 1)
            sid = summary.session_id
            row.addWidget(
                Button(
                    tr("play.hub.continue"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.resume_session_requested.emit(s),
                ),
                0,
                Qt.AlignmentFlag.AlignVCenter,
            )
            row.addWidget(
                Button(
                    tr("play.hub.dismiss"),
                    variant=ButtonVariant.HOLLOW,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, s=sid: self.dismiss_session_requested.emit(s),
                ),
                0,
                Qt.AlignmentFlag.AlignVCenter,
            )
            self._jbi_layout.addLayout(row)

    def set_activity(
        self,
        *,
        analyzed_games: list[dict],
        engine_games: list[dict],
        game_progress: dict[str, dict[str, int]] | None = None,
    ) -> None:
        """Populate the two-column live workspace from lightweight game summaries."""
        self._analyzed_games = list(analyzed_games)
        if game_progress is not None:
            self._game_progress = dict(game_progress)
        self._render_practice_list()

        self._clear_layout(self._engine_layout)
        self._btn_view_engine_history.setVisible(bool(engine_games))
        if not engine_games:
            empty = QHBoxLayout()
            empty.setSpacing(12)
            empty.addWidget(IconLabel("trophy", size=18, tone=TextTone.MUTED))
            empty.addWidget(
                Label(
                    tr("play.hub.empty_engine_matches"),
                    role=TextRole.BODY,
                    tone=TextTone.SECONDARY,
                    wrap=True,
                ),
                1,
            )
            self._engine_layout.addLayout(empty)
        else:
            for idx, g in enumerate(engine_games[:4]):
                if idx > 0:
                    self._engine_layout.addWidget(_row_divider())
                row = QHBoxLayout()
                row.setSpacing(12)
                white = str(g.get("white") or "")
                black = str(g.get("black") or "")
                opp = black if black.startswith("Stockfish") else white
                res = str(g.get("result") or "")
                white_is_user = not white.startswith("Stockfish")
                if res == "1/2-1/2":
                    tone, outcome = "neutral", tr("play.result.draw")
                elif (res == "1-0" and white_is_user) or (
                    res == "0-1" and not white_is_user
                ):
                    tone, outcome = "engine_ready", tr("play.result.victory")
                else:
                    tone, outcome = "blunder", tr("play.result.defeat")
                badge = StatusBadge(outcome, tone=tone, size=BadgeSize.SM)
                badge.setSizePolicy(
                    QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
                )
                row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
                info = QVBoxLayout()
                info.setSpacing(2)
                info.addWidget(
                    Label(
                        tr("play.hub.vs_opponent", opponent=opp or tr("play.game.engine_name")),
                        role=TextRole.BODY,
                        weight=600,
                    )
                )
                parts = []
                date = str(g.get("date") or "").strip()
                if date and "?" not in date:
                    parts.append(date)
                mc = g.get("move_count")
                if mc:
                    parts.append(f"{mc} moves")
                info.addWidget(
                    Label(
                        " · ".join(parts),
                        role=TextRole.CAPTION,
                        tone=TextTone.SECONDARY,
                    )
                )
                row.addLayout(info, 1)
                gid = str(g.get("id") or "")
                if gid:
                    row.addWidget(
                        Button(
                            variant=ButtonVariant.GHOST,
                            size=ButtonSize.SM,
                            icon="arrow-right",
                            icon_position="only",
                            tooltip=tr("play.hub.action.open_match"),
                            on_click=lambda _=False, game_id=gid: self.open_game_requested.emit(
                                game_id
                            ),
                        ),
                        0,
                        Qt.AlignmentFlag.AlignVCenter,
                    )
                self._engine_layout.addLayout(row)

    def set_elo_records(
        self, records: list[tuple[str, int, int, int]]
    ) -> None:
        """Render compact W/D/L breakdown grouped by Stockfish opponent strength."""
        self._clear_layout(self._elo_layout)
        if not records:
            self._elo_box.hide()
            return
        for idx, (label_text, wins, draws, losses) in enumerate(records[:5]):
            if idx > 0:
                self._elo_layout.addWidget(_row_divider())
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addWidget(Label(label_text, role=TextRole.BODY, weight=600), 1)
            badge = StatusBadge(
                f"{wins}W · {draws}D · {losses}L",
                tone="neutral",
                size=BadgeSize.SM,
                mono=True,
            )
            badge.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
            )
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            self._elo_layout.addLayout(row)
        self._elo_box.show()

    def set_puzzle_themes(
        self,
        theme_counts: dict[str, int],
        *,
        total_puzzles: int = 0,
        solved_by_theme: dict[str, int] | None = None,
    ) -> None:
        """Populate a balanced grid of clickable theme cards with progress bars."""
        while self._themes_grid.count():
            child = self._themes_grid.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self._theme_cards = []

        ranked = sorted(
            ((k, int(v)) for k, v in theme_counts.items() if int(v) > 0),
            key=lambda kv: (-kv[1], kv[0]),
        )[:_THEME_GRID_MAX]

        if not ranked:
            self._puzzles_ready_badge.hide()
            self._themes_host.hide()
            self._themes_empty_card.show()
            return

        if total_puzzles > 0:
            self._puzzles_ready_badge.setText(
                tr("play.hub.puzzles_ready", count=total_puzzles)
            )
            self._puzzles_ready_badge.show()
        else:
            self._puzzles_ready_badge.hide()

        solved_map = solved_by_theme or {}
        self._themes_empty_card.hide()
        for idx, (key, count) in enumerate(ranked):
            solved_cnt = min(count, max(0, int(solved_map.get(key, 0) or 0)))
            count_txt = f"{solved_cnt}/{count}" if solved_cnt > 0 else str(count)
            pct = int(round((solved_cnt / count) * 100)) if count > 0 else 0

            tile = Card(
                variant=CardVariant.DEFAULT,
                size=CardSize.MD,
                clickable=True,
                hoverable=True,
            )
            tile.setProperty("themeCountText", count_txt)
            tl = tile.body_layout
            tl.setSpacing(10)

            top = QHBoxLayout()
            top.setSpacing(10)
            top.addWidget(IconLabel(_theme_icon(key), size=16, tone=TextTone.ACCENT))
            top.addWidget(
                ElidedLabel(theme_label(key), role=TextRole.BODY, weight=600),
                1,
            )
            badge = StatusBadge(
                count_txt,
                tone="engine_ready" if solved_cnt >= count and count > 0 else "neutral",
                size=BadgeSize.SM,
                mono=True,
            )
            badge.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
            )
            top.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            tl.addLayout(top)

            bar = MiniBar(
                pct,
                color=Styles.COLOR_ENGINE_READY if pct >= 100 else Styles.COLOR_ACCENT,
                height=4,
                radius=2,
                track_color=Styles.COLOR_BORDER,
                parent=tile,
            )
            tl.addWidget(bar)

            tile.clicked.connect(
                lambda _=False, t=key: self.puzzle_theme_requested.emit(t)
            )
            self._themes_grid.addWidget(
                tile, idx // _THEME_GRID_COLS, idx % _THEME_GRID_COLS
            )
            self._theme_cards.append(tile)
        self._themes_host.show()

    def _render_practice_list(self) -> None:
        self._clear_layout(self._practice_layout)
        mode = str(self.practice_filter.value())
        if mode == "practiced":
            games = [
                g
                for g in self._analyzed_games
                if self._game_progress.get(str(g.get("id") or ""), {}).get("attempted", 0)
                > 0
            ]
            empty_text = tr("play.hub.empty_practiced")
        else:
            games = [
                g
                for g in self._analyzed_games
                if self._game_progress.get(str(g.get("id") or ""), {}).get("attempted", 0)
                == 0
            ]
            empty_text = tr("play.hub.empty_practice")

        if not games:
            empty = QHBoxLayout()
            empty.setSpacing(12)
            empty.addWidget(IconLabel("undo", size=18, tone=TextTone.MUTED))
            empty.addWidget(
                Label(
                    empty_text,
                    role=TextRole.BODY,
                    tone=TextTone.SECONDARY,
                    wrap=True,
                ),
                1,
            )
            self._practice_layout.addLayout(empty)
            return

        for idx, g in enumerate(games[:5]):
            if idx > 0:
                self._practice_layout.addWidget(_row_divider())
            gid = str(g.get("id") or "")
            prog = self._game_progress.get(gid) or {}
            solved = int(prog.get("solved", 0))
            row = QHBoxLayout()
            row.setSpacing(12)
            info = QVBoxLayout()
            info.setSpacing(2)
            white = str(g.get("white") or "White")
            black = str(g.get("black") or "Black")
            info.addWidget(
                Label(
                    tr("play.retry.matchup", white=white, black=black),
                    role=TextRole.BODY,
                    weight=600,
                )
            )
            opening = str(g.get("opening") or "").strip()
            tail_parts = []
            date = str(g.get("date") or "").strip()
            if date and "?" not in date:
                tail_parts.append(date)
            res = str(g.get("result") or "").strip()
            if res:
                tail_parts.append(res)
            meta_row = QHBoxLayout()
            meta_row.setContentsMargins(0, 0, 0, 0)
            meta_row.setSpacing(0)
            if opening:
                open_lbl = ElidedLabel(
                    opening,
                    role=TextRole.CAPTION,
                    tone=TextTone.SECONDARY,
                )
                open_lbl.setSizePolicy(
                    QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred
                )
                meta_row.addWidget(open_lbl, 1)
            if tail_parts:
                tail_txt = f" · {' · '.join(tail_parts)}" if opening else " · ".join(tail_parts)
                meta_row.addWidget(
                    Label(
                        tail_txt,
                        role=TextRole.CAPTION,
                        tone=TextTone.SECONDARY,
                    ),
                    0,
                )
            meta_row.addStretch(1)
            info.addLayout(meta_row)
            row.addLayout(info, 1)
            if solved > 0:
                total = int(prog.get("total", 0))
                if total > 0:
                    badge_text = tr(
                        "play.hub.fixed_ratio_badge",
                        solved=solved,
                        total=max(solved, total),
                    )
                    tone = "engine_ready" if solved >= total else "neutral"
                else:
                    badge_text = tr("play.hub.fixed_badge", count=solved)
                    tone = "engine_ready"
                badge = StatusBadge(
                    badge_text,
                    tone=tone,
                    size=BadgeSize.SM,
                )
                badge.setSizePolicy(
                    QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
                )
                row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
            row.addWidget(
                Button(
                    tr("play.hub.mode.retry.cta"),
                    variant=ButtonVariant.HOLLOW,
                    size=ButtonSize.SM,
                    on_click=lambda _=False, game_id=gid: self.retry_game_requested.emit(
                        game_id
                    ),
                ),
                0,
                Qt.AlignmentFlag.AlignVCenter,
            )
            self._practice_layout.addLayout(row)
