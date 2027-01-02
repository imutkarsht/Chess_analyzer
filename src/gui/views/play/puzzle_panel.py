# SPDX-License-Identifier: GPL-3.0-only
"""Multi-move tactical Puzzles drill panel reusing the shared Board and OverlayManager."""

from __future__ import annotations

from typing import Any

import chess
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.backend.play import (
    PlayProgressStore,
    PuzzleCorpusReport,
    PuzzleDriver,
    PuzzleItem,
    extract_puzzles_from_games,
    filter_and_sort_puzzles,
)
from src.gui.board import Board, BoardConfig
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Checkbox,
    CheckboxVariant,
    FlowLayout,
    Label,
    OverlayManager,
    SegmentedControl,
    Select,
    SelectSize,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.gui.resources import ResourceManager
from src.gui.styles import Styles
from src.gui.tactics_meta import motif_meta
from src.gui.theme import Motion
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.i18n import tr
from src.utils.sound_events import ILLEGAL_SOUND, resolve_played_move_sound
from src.workers.play import PuzzleCorpusWorker

SESSION_BATCH_SIZE = 20
_WRONG_FLASH_MS = 450
_CORRECT_FLASH_MS = 320
_INTRO_DELAY_MS = 240
_REPLY_DELAY_MS = 300

_DIFF_TONES: dict[str, str] = {
    "easy": "engine_ready",
    "medium": "mistake",
    "hard": "blunder",
}


def _difficulty_label(difficulty: str) -> str:
    if difficulty == "easy":
        return tr("play.puzzle.difficulty.easy")
    if difficulty == "medium":
        return tr("play.puzzle.difficulty.medium")
    if difficulty == "hard":
        return tr("play.puzzle.difficulty.hard")
    return tr("play.puzzle.difficulty.all")


def theme_label(theme: str) -> str:
    if theme == "mate_in_1":
        return tr("play.puzzle.theme.mate_in_1")
    if theme == "mate_in_2":
        return tr("play.puzzle.theme.mate_in_2")
    if theme == "mate_in_3":
        return tr("play.puzzle.theme.mate_in_3")
    if theme == "defensive_move":
        return tr("play.puzzle.theme.defensive_move")
    if theme == "endgame":
        return tr("play.puzzle.theme.endgame")
    if theme == "pawn_endgame":
        return tr("play.puzzle.theme.pawn_endgame")
    if theme == "rook_endgame":
        return tr("play.puzzle.theme.rook_endgame")
    return motif_meta(theme).label


def _objective_text(item: PuzzleItem) -> str:
    if item.objective == "mate" and item.mate_in is not None:
        return tr("play.puzzle.objective.mate", count=item.mate_in)
    if item.objective == "save":
        return tr("play.puzzle.objective.save")
    return tr("play.puzzle.objective.win")


class PuzzlePanel(QWidget):
    """Interactive multi-move tactical puzzle trainer built from analyzed games."""

    back_requested = pyqtSignal()
    play_engine_requested = pyqtSignal()
    play_position_requested = pyqtSignal(str, bool)  # fen, chess960
    open_history_requested = pyqtSignal()
    open_analysis_move_requested = pyqtSignal(str, int, str, str)  # game_id, ply, fen, uci
    progress_changed = pyqtSignal()

    def __init__(
        self,
        *,
        config_manager=None,
        history_manager=None,
        progress_store: PlayProgressStore | None = None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.config_manager = config_manager
        self.history_manager = history_manager
        self.progress_store = progress_store or PlayProgressStore()

        self._report: PuzzleCorpusReport | None = None
        self._corpus_key: dict[str, Any] | None = None
        self._remaining_pool: list[PuzzleItem] = []
        self._worker: PuzzleCorpusWorker | None = None
        self._corpus_game_id: str | None = None
        self._queue: list[PuzzleItem] = []
        self._index = 0
        self._driver: PuzzleDriver | None = None
        self._active_fen = ""
        self._hint_stage = 0  # 0 = none, 1 = source square, 2 = arrow
        self._item_attempts = 0
        self._item_resolved = False
        self._item_revealed = False
        self._item_solution_uci: str | None = None
        self._item_had_wrong = False
        self._step_seq = 0
        self._syncing_themes = False
        self._pending_theme: str | None = None

        self._session_solved = 0
        self._session_first_try = 0
        self._session_attempted = 0
        self._session_missed: list[PuzzleItem] = []

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Single-line header bar matching Explorer / Retry Mistakes
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 8, 20, 8)
        header_layout.setSpacing(10)
        header_layout.addWidget(
            Label(tr("play.puzzle.title"), role=TextRole.SUBHEADING, weight=700)
        )
        self._progress_badge = StatusBadge(
            "0 / 0", tone="neutral", size=BadgeSize.SM, mono=True
        )
        self._progress_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        header_layout.addWidget(self._progress_badge)
        self._streak_badge = StatusBadge(
            "", tone="accent", size=BadgeSize.SM, mono=True
        )
        self._streak_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._streak_badge.hide()
        header_layout.addWidget(self._streak_badge)
        header_layout.addStretch(1)
        header_layout.addWidget(
            Button(
                tr("play.setup.back"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.SM,
                on_click=self.back_requested.emit,
            )
        )
        outer.addWidget(header_bar)

        # Main split (matches Explorer / Play vs Engine / Retry Mistakes)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(2)

        left_panel = QWidget()
        Styles.apply_background(left_panel)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(12, 12, 8, 12)
        left_layout.setSpacing(8)

        self.board = Board(
            BoardConfig(
                interactive=True,
                show_eval_bar=False,
                show_best_move_arrow=True,
                classification_overlay="none",
            )
        )
        self.board.move_made.connect(self._on_user_move_made)
        self.board.sound_event.connect(self._on_sound_event)
        left_layout.addWidget(self.board, 1)
        self.splitter.addWidget(left_panel)

        # Flat canvas right inspector rail (zero nested box-in-box borders)
        right_panel = QWidget()
        Styles.apply_background(right_panel)
        right_panel.setMinimumWidth(360)
        right_panel.setMaximumWidth(440)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 12, 16, 12)
        right_layout.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        Styles.apply_transparent(scroll)

        inspector = QWidget()
        Styles.apply_background(inspector)
        cl = QVBoxLayout(inspector)
        cl.setContentsMargins(0, 0, 2, 0)
        cl.setSpacing(14)

        # Source filter
        src_group = QVBoxLayout()
        src_group.setSpacing(6)
        src_group.addWidget(
            Label(tr("play.puzzle.filter.source"), role=TextRole.CAPTION, weight=600)
        )
        self.source_control = SegmentedControl(
            [
                (tr("play.puzzle.source.all"), "all"),
                (tr("play.puzzle.source.missed"), "missed"),
                (tr("play.puzzle.source.opponent"), "opponent"),
                (tr("play.puzzle.source.own"), "own"),
            ],
            value="all",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.source_control.valueChanged.connect(lambda _v: self._apply_filters())
        src_group.addWidget(self.source_control)
        cl.addLayout(src_group)

        # Difficulty filter
        diff_group = QVBoxLayout()
        diff_group.setSpacing(6)
        diff_group.addWidget(
            Label(tr("play.puzzle.filter.difficulty"), role=TextRole.CAPTION, weight=600)
        )
        self.difficulty_control = SegmentedControl(
            [
                (tr("play.puzzle.difficulty.all"), "all"),
                (tr("play.puzzle.difficulty.easy"), "easy"),
                (tr("play.puzzle.difficulty.medium"), "medium"),
                (tr("play.puzzle.difficulty.hard"), "hard"),
            ],
            value="all",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.difficulty_control.valueChanged.connect(lambda _v: self._apply_filters())
        diff_group.addWidget(self.difficulty_control)
        cl.addLayout(diff_group)

        # Theme dropdown + Hide solved toggle
        theme_row = QHBoxLayout()
        theme_row.setSpacing(10)
        self.theme_select = Select(
            [(tr("play.puzzle.theme.all"), "all")],
            value="all",
            size=SelectSize.SM,
            on_change=lambda _v: self._on_theme_changed(),
            parent=self,
        )
        self.chk_hide_solved = Checkbox(
            tr("play.retry.filter.hide_solved"), variant=CheckboxVariant.COMPACT
        )
        hide_default = (
            bool(self.config_manager.get("play_hide_solved_default", True))
            if self.config_manager is not None
            else True
        )
        self.chk_hide_solved.setChecked(hide_default)
        self.chk_hide_solved.toggled.connect(lambda _c: self._apply_filters())
        theme_row.addWidget(self.theme_select, 1)
        theme_row.addWidget(self.chk_hide_solved, 0)
        cl.addLayout(theme_row)

        cl.addSpacing(2)

        # Active puzzle context card (single-level Card directly on canvas)
        self._context_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        ctx = self._context_card.body_layout
        ctx.setSpacing(8)
        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        self._turn_badge = StatusBadge("", tone="accent", size=BadgeSize.SM)
        self._turn_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._diff_badge = StatusBadge("", tone="neutral", size=BadgeSize.SM)
        self._diff_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._moves_badge = StatusBadge("", tone="neutral", size=BadgeSize.SM, mono=True)
        self._moves_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        badge_row.addWidget(self._turn_badge)
        badge_row.addWidget(self._diff_badge)
        badge_row.addWidget(self._moves_badge)
        badge_row.addStretch(1)
        ctx.addLayout(badge_row)

        self._objective_label = Label("", role=TextRole.SUBHEADING, weight=700, wrap=True)
        self._matchup_label = Label("", role=TextRole.BODY, weight=600, wrap=True)
        self._meta_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True)
        ctx.addWidget(self._objective_label)
        ctx.addWidget(self._matchup_label)
        ctx.addWidget(self._meta_label)

        # Theme tags stay hidden until solved/revealed so we never spoil the tactic.
        self._theme_tags_host = QWidget()
        self._theme_tags_layout = FlowLayout(
            self._theme_tags_host, horizontal_spacing=6, vertical_spacing=6
        )
        self._theme_tags_host.hide()
        ctx.addWidget(self._theme_tags_host)
        cl.addWidget(self._context_card)

        # Feedback card (single-level)
        self._feedback_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        fb = self._feedback_card.body_layout
        fb.setSpacing(6)
        self._feedback_title = Label("", role=TextRole.BODY, weight=600, wrap=True)
        self._feedback_detail = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
        )
        self.btn_explore_alt = Button(
            tr("play.puzzle.action.explore_alt"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            on_click=self._explore_alternative,
        )
        self.btn_explore_alt.hide()
        fb.addWidget(self._feedback_title)
        fb.addWidget(self._feedback_detail)
        fb.addWidget(self.btn_explore_alt)
        self._feedback_card.hide()
        cl.addWidget(self._feedback_card)

        # Empty-state card (with contextual actions)
        self._empty_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        el = self._empty_card.body_layout
        el.setSpacing(10)
        self._empty_title = Label("", role=TextRole.BODY, weight=600, wrap=True)
        self._empty_body = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
        )
        el.addWidget(self._empty_title)
        el.addWidget(self._empty_body)
        self._empty_actions = QVBoxLayout()
        self._empty_actions.setSpacing(6)
        el.addLayout(self._empty_actions)
        self._empty_card.hide()
        cl.addWidget(self._empty_card)

        # Session progress strip (value-first Apple Health hierarchy)
        self._session_stats_card = Card(variant=CardVariant.SUBTLE, size=CardSize.MD)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self._stat_solved = Label("0", role=TextRole.SUBHEADING, weight=700)
        self._stat_streak = Label("0", role=TextRole.SUBHEADING, weight=700)
        self._stat_left = Label("0", role=TextRole.SUBHEADING, weight=700)
        for val_lbl, cap_text in (
            (self._stat_solved, tr("play.puzzle.stat.solved")),
            (self._stat_streak, tr("play.puzzle.stat.streak")),
            (self._stat_left, tr("play.puzzle.stat.left")),
        ):
            col = QVBoxLayout()
            col.setSpacing(2)
            col.addWidget(val_lbl, 0, Qt.AlignmentFlag.AlignCenter)
            col.addWidget(
                Label(cap_text, role=TextRole.CAPTION, tone=TextTone.SECONDARY),
                0,
                Qt.AlignmentFlag.AlignCenter,
            )
            stats_row.addLayout(col, 1)
        self._session_stats_card.body_layout.addLayout(stats_row)
        cl.addWidget(self._session_stats_card)

        cl.addStretch(1)
        scroll.setWidget(inspector)
        right_layout.addWidget(scroll, 1)

        # Bottom controls
        self._actions_wrap = QWidget()
        al = QVBoxLayout(self._actions_wrap)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(6)

        row_top = QHBoxLayout()
        row_top.setSpacing(6)
        self.btn_hint = Button(
            tr("play.retry.action.hint"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._show_hint,
        )
        self.btn_solution = Button(
            tr("play.puzzle.action.show_solution"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._show_solution,
        )
        row_top.addWidget(self.btn_hint)
        row_top.addWidget(self.btn_solution)
        al.addLayout(row_top)

        row_handoff = QHBoxLayout()
        row_handoff.setSpacing(6)
        self.btn_play_here = Button(
            tr("play.handoff.play_from_here"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._play_from_here,
        )
        self.btn_open_analysis = Button(
            tr("play.retry.action.open_analysis"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._open_in_analysis,
        )
        row_handoff.addWidget(self.btn_play_here)
        row_handoff.addWidget(self.btn_open_analysis)
        al.addLayout(row_handoff)

        self.btn_next = Button(
            tr("play.retry.action.skip"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.MD,
            full_width=True,
            on_click=self._advance,
        )
        al.addWidget(self.btn_next)
        right_layout.addWidget(self._actions_wrap)

        self.splitter.addWidget(right_panel)
        self.splitter.setSizes([720, 420])
        outer.addWidget(self.splitter, 1)

    # ------------------------------------------------------------------
    # Loading & filtering
    # ------------------------------------------------------------------
    def _on_sound_event(self, event: str) -> None:
        ResourceManager().play_sound(event)

    def _configured_usernames(self) -> list[str]:
        if self.config_manager is None:
            return []
        names: list[str] = []
        for key in ("chesscom_username", "lichess_username"):
            val = str(self.config_manager.get(key) or "").strip()
            if val:
                names.append(val)
        return names

    def stop_worker(self) -> None:
        self._step_seq += 1
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.cancel()
            if worker.isRunning():
                worker.wait(3000)
            remove_worker(worker)

    def shutdown(self) -> None:
        self.stop_worker()

    def invalidate_corpus(self) -> None:
        """Drop in-memory and disk puzzle caches so the next open re-indexes."""
        self.stop_worker()
        self._report = None
        self._corpus_key = None
        self.progress_store.invalidate_puzzle_index()

    def _build_index_key(
        self,
        *,
        usernames: list[str],
        include_engine: bool,
    ) -> tuple[dict[str, Any] | None, tuple[int, int] | None]:
        """Return ``(cache_key, (total_games, unanalyzed_games))`` when supported."""
        if self.history_manager is None or not hasattr(
            self.history_manager, "get_puzzle_corpus_signature"
        ):
            return None, None
        try:
            sig = self.history_manager.get_puzzle_corpus_signature()
        except Exception:
            return None, None
        key = {
            "sig": list(sig),
            "users": sorted({u.strip().lower() for u in usernames if u.strip()}),
            "engine": bool(include_engine),
        }
        return key, (int(sig[0]), int(sig[2]))

    def _apply_pending_theme(self) -> None:
        if self._pending_theme is None:
            return
        target = self._pending_theme
        self._pending_theme = None
        self._syncing_themes = True
        try:
            self.source_control.set_value("all")
            self.difficulty_control.set_value("all")
            if not self.theme_select.set_current_value(target):
                self.theme_select.set_current_value("all")
        finally:
            self._syncing_themes = False

    def reload_corpus(
        self,
        *,
        game_id: str | None = None,
        theme: str | None = None,
        sync: bool = False,
    ) -> None:
        """Load analyzed games off the UI thread with in-memory & disk caching."""
        self.stop_worker()
        self._corpus_game_id = game_id
        self._pending_theme = theme or None
        usernames = self._configured_usernames()
        include_engine = (
            bool(self.config_manager.get("play_include_in_stats", False))
            if self.config_manager is not None
            else False
        )
        index_key, counts = (
            self._build_index_key(
                usernames=usernames, include_engine=include_engine
            )
            if game_id is None
            else (None, None)
        )

        # Instant in-memory reuse when neither DB signature nor filters changed.
        if (
            game_id is None
            and index_key is not None
            and self._report is not None
            and self._corpus_key == index_key
        ):
            self._apply_pending_theme()
            self._apply_filters()
            return

        def _load_games() -> list[dict]:
            if self.history_manager is None:
                return []
            try:
                if hasattr(self.history_manager, "get_games_for_puzzles"):
                    return self.history_manager.get_games_for_puzzles(game_id=game_id)
                return self.history_manager.get_all_games()
            except Exception:
                return []

        def _counts_loader() -> tuple[int, int]:
            if counts is not None:
                return counts
            return 0, 0

        if sync:
            cached = (
                self.progress_store.load_puzzle_index(index_key)
                if game_id is None and index_key is not None
                else None
            )
            if cached is not None:
                self._corpus_key = index_key
                self._on_corpus_ready(cached)
                return
            report = extract_puzzles_from_games(
                _load_games(),
                usernames=usernames,
                include_engine_games=include_engine,
                game_id=game_id,
                total_games_override=counts[0] if counts is not None else None,
                unanalyzed_games_override=counts[1] if counts is not None else None,
            )
            if game_id is None and index_key is not None:
                self.progress_store.save_puzzle_index(index_key, report)
                self._corpus_key = index_key
            else:
                self._corpus_key = None
            self._on_corpus_ready(report)
            return

        self._show_loading_state()
        self._corpus_key = index_key
        worker = PuzzleCorpusWorker(
            _load_games,
            usernames=usernames,
            include_engine_games=include_engine,
            game_id=game_id,
            counts_loader=_counts_loader if counts is not None else None,
            index_key=index_key,
            progress_store=self.progress_store,
            parent=self,
        )
        worker.corpus_ready.connect(self._on_corpus_ready)
        worker.done.connect(lambda w=worker: self._release_worker(w))
        self._worker = worker
        register_worker(worker)
        worker.start()

    def _release_worker(self, worker: PuzzleCorpusWorker) -> None:
        remove_worker(worker)
        if self._worker is worker:
            self._worker = None

    def _show_loading_state(self) -> None:
        self._context_card.hide()
        self._feedback_card.hide()
        self._actions_wrap.hide()
        self._clear_empty_actions()
        self._empty_title.setText(tr("play.puzzle.loading"))
        self._empty_body.setText("")
        self._empty_card.show()

    def _cache_theme_summary(self) -> None:
        if self._report is None or self._corpus_game_id is not None:
            return
        solved_keys = self.progress_store.solved_puzzle_keys()
        solved_by_theme: dict[str, int] = {}
        for p in self._report.items:
            if p.item_key not in solved_keys:
                continue
            for t in p.themes:
                solved_by_theme[t] = solved_by_theme.get(t, 0) + 1
        self.progress_store.record_puzzle_theme_counts(
            self._report.theme_counts,
            total_puzzles=len(self._report.items),
            solved_by_theme=solved_by_theme,
        )

    def _on_corpus_ready(self, report: PuzzleCorpusReport) -> None:
        self._report = report
        if self._corpus_game_id is None:
            self._cache_theme_summary()
            self.progress_changed.emit()
        self._refresh_theme_options(report.theme_counts)
        self._apply_pending_theme()
        self._apply_filters()

    def _refresh_theme_options(self, theme_counts: dict[str, int]) -> None:
        current = str(self.theme_select.current_value() or "all")
        sorted_themes = sorted(
            theme_counts.items(), key=lambda kv: (-kv[1], kv[0])
        )
        options = [(tr("play.puzzle.theme.all"), "all")]
        for key, count in sorted_themes:
            options.append((f"{theme_label(key)} ({count})", key))
        self._syncing_themes = True
        try:
            self.theme_select.set_options(options, preserve_value=False, emit=False)
            if any(val == current for _lbl, val in options):
                self.theme_select.set_current_value(current)
        finally:
            self._syncing_themes = False

    def _on_theme_changed(self) -> None:
        if not self._syncing_themes:
            self._apply_filters()

    def _batch_size(self) -> int:
        if self.config_manager is None:
            return SESSION_BATCH_SIZE
        try:
            size = int(self.config_manager.get("play_batch_size", SESSION_BATCH_SIZE) or SESSION_BATCH_SIZE)
        except (TypeError, ValueError):
            return SESSION_BATCH_SIZE
        return max(5, min(100, size))

    def _apply_filters(self) -> None:
        if self._report is None:
            return
        exclude = (
            self.progress_store.solved_puzzle_keys()
            if self.chk_hide_solved.isChecked()
            else frozenset()
        )
        filtered, _theme_counts = filter_and_sort_puzzles(
            self._report.items,
            source=str(self.source_control.value()),
            difficulty=str(self.difficulty_control.value()),
            theme=str(self.theme_select.current_value() or "all"),
            exclude_keys=exclude,
        )
        batch_size = self._batch_size()
        batch = filtered[:batch_size]
        self._remaining_pool = filtered[batch_size:]
        self._start_queue(batch)

    def _start_queue(self, items: list[PuzzleItem]) -> None:
        self._queue = list(items)
        self._index = 0
        self._session_solved = 0
        self._session_first_try = 0
        self._session_attempted = 0
        self._session_missed = []
        if not self._queue:
            self._show_empty_state()
            return
        self._empty_card.hide()
        self._context_card.show()
        self._actions_wrap.show()
        self._load_current_item()

    def _current_item(self) -> PuzzleItem | None:
        if 0 <= self._index < len(self._queue):
            return self._queue[self._index]
        return None

    # ------------------------------------------------------------------
    # Active puzzle loading & intro blunder animation
    # ------------------------------------------------------------------
    def _clear_theme_tags(self) -> None:
        while self._theme_tags_layout.count():
            child = self._theme_tags_layout.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _show_theme_tags(self, themes: tuple[str, ...]) -> None:
        self._clear_theme_tags()
        if not themes:
            self._theme_tags_host.hide()
            return
        for theme in themes[:4]:
            tag = StatusBadge(theme_label(theme), tone="neutral", size=BadgeSize.SM)
            tag.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            self._theme_tags_layout.addWidget(tag)
        self._theme_tags_host.show()

    def _load_current_item(self) -> None:
        item = self._current_item()
        if item is None:
            self._show_session_summary()
            return

        self._step_seq += 1
        seq = self._step_seq
        self._driver = PuzzleDriver(item)
        self._active_fen = item.fen_before
        self._hint_stage = 0
        self._item_attempts = 0
        self._item_resolved = False
        self._item_revealed = False
        self._item_solution_uci = None
        self._item_had_wrong = False

        self._feedback_card.hide()
        self.btn_explore_alt.hide()
        self._clear_theme_tags()
        self._theme_tags_host.hide()

        self._progress_badge.setText(f"{self._index + 1} / {len(self._queue)}")
        self._update_session_stats()

        turn_text = (
            tr("play.setup.white_to_move")
            if item.player_color is chess.WHITE
            else tr("play.setup.black_to_move")
        )
        self._turn_badge.setText(turn_text)
        self._diff_badge.setText(_difficulty_label(item.difficulty))
        self._diff_badge.set_tone(_DIFF_TONES.get(item.difficulty, "neutral"))
        if item.user_moves_count > 1:
            self._moves_badge.setText(
                tr("play.puzzle.moves_count", count=item.user_moves_count)
            )
            self._moves_badge.show()
        else:
            self._moves_badge.hide()

        self._objective_label.setText(_objective_text(item))
        self._matchup_label.setText(
            tr("play.retry.matchup", white=item.white, black=item.black)
        )
        meta_parts = [f"Move {item.move_number}"]
        if item.date:
            meta_parts.append(item.date)
        if item.opening:
            meta_parts.append(item.opening)
        self._meta_label.setText(" · ".join(meta_parts))

        self.board.is_chess960 = item.chess960
        self.board.is_flipped = item.player_color is chess.BLACK
        self.board.selected_square = None
        self.board.legal_destinations = []
        self.board.set_best_move(None)
        self.board.set_premove_squares(None)

        # Animate the opponent's intro blunder when visible so the threat reads clearly.
        animate_intro = (
            bool(self.config_manager.get("play_animate_intro", True))
            if self.config_manager is not None
            else True
        )
        can_animate_intro = (
            animate_intro
            and bool(item.intro_move_uci)
            and self.isVisible()
            and Motion.should_animate()
        )
        if can_animate_intro and item.intro_move_uci:
            self.board.board = chess.Board(item.fen_start, chess960=item.chess960)
            self.board.last_move = None
            self.board.set_interactive(False)
            self.board.draw_interactive_overlays()
            self.board.svg_widget.update()
            QTimer.singleShot(
                _INTRO_DELAY_MS,
                lambda s=seq, it=item: self._play_intro_move(s, it),
            )
        else:
            self._set_board_ready(item)

        self.btn_hint.setEnabled(True)
        self.btn_solution.setEnabled(True)
        self.btn_play_here.setEnabled(False)
        self.btn_next.setText(tr("play.retry.action.skip"))
        self.btn_next.set_variant(ButtonVariant.HOLLOW)

    def _play_intro_move(self, seq: int, item: PuzzleItem) -> None:
        if seq != self._step_seq or self._item_resolved or not item.intro_move_uci:
            return
        board = chess.Board(item.fen_start, chess960=item.chess960)
        try:
            intro_move = chess.Move.from_uci(item.intro_move_uci)
        except ValueError:
            self._set_board_ready(item)
            return
        if intro_move not in board.legal_moves:
            self._set_board_ready(item)
            return
        event = resolve_played_move_sound(board, intro_move)
        moving = self.board._moving_pieces(intro_move)
        board.push(intro_move)
        self.board.board = board
        self.board.last_move = intro_move
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()
        self.board._start_piece_transition(moving)
        self._on_sound_event(event)

    def _set_board_ready(self, item: PuzzleItem) -> None:
        board = chess.Board(item.fen_before, chess960=item.chess960)
        self.board.board = board
        if item.intro_move_uci:
            try:
                self.board.last_move = chess.Move.from_uci(item.intro_move_uci)
            except ValueError:
                self.board.last_move = None
        else:
            self.board.last_move = None
        self.board.selected_square = None
        self.board.legal_destinations = []
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()

    # ------------------------------------------------------------------
    # Multi-move solving & feedback
    # ------------------------------------------------------------------
    def _reset_board_to_active(self, item: PuzzleItem) -> None:
        self.board.board = chess.Board(self._active_fen, chess960=item.chess960)
        self.board.selected_square = None
        self.board.legal_destinations = []
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()

    def _on_user_move_made(self, _fen: str) -> None:
        item = self._current_item()
        driver = self._driver
        if (
            item is None
            or driver is None
            or self._item_resolved
            or not self.board.board.move_stack
        ):
            return

        move = self.board.board.move_stack[-1]
        is_first_step = driver.step == 0
        self._item_attempts += 1
        action = driver.on_user_move(self.board.board, move)

        if action.feedback == "solved":
            if is_first_step:
                self._item_solution_uci = move.uci()
            else:
                self._item_solution_uci = item.solution_ucis[0]
            self._finish_item(item, solved=True)
            return

        if action.feedback == "continue":
            if is_first_step:
                self._item_solution_uci = move.uci()
            self._hint_stage = 0
            self.board.set_best_move(None)
            self.board.set_interactive(False)
            self.board.set_premove_squares(
                (move.from_square, move.to_square),
                color_attr="COLOR_ENGINE_READY",
            )
            remaining = max(1, (len(item.solution_ucis) - driver.step + 1) // 2)
            self._show_feedback(
                tr("play.puzzle.feedback.keep_going"),
                tr("play.puzzle.feedback.moves_left", count=remaining),
            )
            reply_uci = driver.pending_reply_uci
            self._step_seq += 1
            seq = self._step_seq
            if reply_uci:
                QTimer.singleShot(
                    _REPLY_DELAY_MS,
                    lambda s=seq, it=item, r=reply_uci: self._play_opponent_reply(s, it, r),
                )
            else:
                self._active_fen = self.board.board.fen()
                self.board.set_interactive(True)
            return

        # Wrong or repeated mistake: mark first-try lost, flash crimson, snap back.
        self._item_had_wrong = True
        if action.feedback == "repeated":
            self._show_feedback(
                tr("play.retry.feedback.repeated"),
                tr("play.retry.feedback.repeated_detail", move=item.played_san),
            )
        else:
            self._show_feedback(
                tr("play.retry.feedback.incorrect"),
                tr("play.retry.feedback.try_again"),
            )
        self._flash_wrong_move(item, move)

    def _play_opponent_reply(
        self, seq: int, item: PuzzleItem, reply_uci: str
    ) -> None:
        if seq != self._step_seq or self._item_resolved:
            return
        board = self.board.board.copy(stack=True)
        try:
            reply_move = chess.Move.from_uci(reply_uci)
        except ValueError:
            self._active_fen = board.fen()
            self.board.set_premove_squares(None)
            self.board.set_interactive(True)
            return
        if reply_move not in board.legal_moves:
            self._active_fen = board.fen()
            self.board.set_premove_squares(None)
            self.board.set_interactive(True)
            return
        event = resolve_played_move_sound(board, reply_move)
        moving = self.board._moving_pieces(reply_move)
        board.push(reply_move)
        self._active_fen = board.fen()
        self.board.board = board
        self.board.last_move = reply_move
        self.board.set_premove_squares(None)
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()
        if self.isVisible() and Motion.should_animate():
            self.board._start_piece_transition(moving)
        self._on_sound_event(event)

    def _flash_wrong_move(self, item: PuzzleItem, move: chess.Move) -> None:
        self._step_seq += 1
        seq = self._step_seq
        self.board.sound_event.emit(ILLEGAL_SOUND)
        self.board.set_interactive(False)
        self.board.set_premove_squares(
            (move.from_square, move.to_square),
            color_attr="COLOR_BLUNDER",
        )

        def _restore() -> None:
            if seq != self._step_seq or self._item_resolved:
                return
            self.board.set_premove_squares(None)
            self._reset_board_to_active(item)

        QTimer.singleShot(_WRONG_FLASH_MS, _restore)

    def _finish_item(self, item: PuzzleItem, *, solved: bool) -> None:
        self._item_resolved = True
        self._step_seq += 1
        first_try = solved and not self._item_had_wrong and not self._item_revealed
        self._session_attempted += 1
        if solved:
            self._session_solved += 1
            if first_try:
                self._session_first_try += 1
            if self.board.board.move_stack:
                mv = self.board.board.move_stack[-1]
                self.board.set_premove_squares(
                    (mv.from_square, mv.to_square),
                    color_attr="COLOR_ENGINE_READY",
                )
        else:
            self._session_missed.append(item)
            self.board.set_premove_squares(None)

        self.board.set_best_move(None)
        self.board.set_interactive(False)
        self.progress_store.record_puzzle_result(
            item.item_key,
            solved=solved,
            first_try=first_try,
            revealed=self._item_revealed,
            themes=item.themes,
        )
        self.progress_changed.emit()

        self._show_theme_tags(item.themes)
        detail = self._format_solution_detail(item)
        title = (
            tr("play.puzzle.feedback.solved")
            if solved
            else tr("play.puzzle.feedback.revealed")
        )
        self._show_feedback(title, detail)
        self.btn_explore_alt.setVisible(bool(item.alt_uci))
        self._update_session_stats()

        self.btn_hint.setEnabled(False)
        self.btn_solution.setEnabled(False)
        self.btn_play_here.setEnabled(True)
        is_last = self._index >= len(self._queue) - 1
        self.btn_next.setText(
            tr("play.retry.action.finish") if is_last else tr("play.puzzle.action.next")
        )
        self.btn_next.set_variant(ButtonVariant.PRIMARY)

    def _show_hint(self) -> None:
        item = self._current_item()
        driver = self._driver
        if item is None or driver is None or self._item_resolved:
            return
        if driver.step >= len(item.solution_ucis):
            return
        target_uci = item.solution_ucis[driver.step]
        try:
            mv = chess.Move.from_uci(target_uci)
        except ValueError:
            return
        self._hint_stage = min(2, self._hint_stage + 1)
        if self._hint_stage == 1:
            self.board.set_best_move(None)
            self.board.set_premove_squares(
                (mv.from_square, mv.from_square),
                color_attr="COLOR_ACCENT",
            )
            self._show_feedback(
                tr("play.retry.feedback.hint_piece"),
                tr("play.puzzle.feedback.hint_again"),
            )
        else:
            self.board.set_premove_squares(None)
            self.board.set_best_move(target_uci)
            self._show_feedback(
                tr("play.retry.feedback.hint_move"),
                tr("play.puzzle.feedback.hint_arrow"),
            )

    def _show_solution(self) -> None:
        item = self._current_item()
        if item is None or self._item_resolved:
            return
        self._item_revealed = True
        self._item_solution_uci = item.solution_ucis[0]

        board = chess.Board(item.fen_before, chess960=item.chess960)
        last_mv: chess.Move | None = None
        for uci in item.solution_ucis:
            try:
                mv = chess.Move.from_uci(uci)
            except ValueError:
                break
            if mv not in board.legal_moves:
                break
            board.push(mv)
            last_mv = mv
        self.board.board = board
        self.board.last_move = last_mv
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()
        self._finish_item(item, solved=False)

    def _format_solution_detail(self, item: PuzzleItem) -> str:
        from src.utils.format_utils import format_eval

        lines: list[str] = []
        if item.solution_sans:
            lines.append(
                tr("play.retry.feedback.line", line=" ".join(item.solution_sans))
            )
        if item.alt_san_line:
            alt_score = format_eval(
                item.alt_eval_cp,
                item.alt_eval_mate,
                mate_style="M",
                decimals=1,
                none_text="",
            )
            if alt_score:
                lines.append(
                    tr(
                        "play.puzzle.feedback.alt_line_scored",
                        line=item.alt_san_line,
                        score=alt_score,
                    )
                )
            else:
                lines.append(
                    tr("play.puzzle.feedback.alt_line", line=item.alt_san_line)
                )
        if item.is_missed and item.played_san:
            if item.explanation:
                lines.append(
                    tr(
                        "play.retry.feedback.played_note",
                        move=item.played_san,
                        note=item.explanation,
                    )
                )
            else:
                lines.append(
                    tr(
                        "play.retry.feedback.repeated_detail",
                        move=item.played_san,
                    )
                )
        return "\n".join(lines)

    def _explore_alternative(self) -> None:
        item = self._current_item()
        if item is None or not item.alt_uci:
            return
        self.open_analysis_move_requested.emit(
            item.game_id, item.ply, item.fen_before, item.alt_uci
        )

    def _update_session_stats(self) -> None:
        stats = self.progress_store.puzzle_stats()
        left = max(0, len(self._queue) - self._index - (1 if self._item_resolved else 0))
        self._stat_solved.setText(str(self._session_solved))
        self._stat_streak.setText(str(stats.streak))
        self._stat_left.setText(str(left + len(self._remaining_pool)))
        if stats.streak >= 2:
            self._streak_badge.setText(
                tr("play.puzzle.streak_badge", count=stats.streak)
            )
            self._streak_badge.show()
        else:
            self._streak_badge.hide()

    def _show_feedback(self, title: str, detail: str) -> None:
        self._feedback_title.setText(title)
        self._feedback_detail.setText(detail)
        if not self._item_resolved:
            self.btn_explore_alt.hide()
        self._feedback_card.show()

    def _advance(self) -> None:
        if self._index < len(self._queue) - 1:
            self._index += 1
            self._load_current_item()
        else:
            self._show_session_summary()

    def _play_from_here(self) -> None:
        item = self._current_item()
        if item is None:
            return
        self.play_position_requested.emit(item.end_fen, item.chess960)

    def _open_in_analysis(self) -> None:
        item = self._current_item()
        if item is None:
            return
        fen = item.fen_before if self._item_solution_uci else ""
        uci = self._item_solution_uci or ""
        self.open_analysis_move_requested.emit(item.game_id, item.ply, fen, uci)

    # ------------------------------------------------------------------
    # Empty states & summary overlay
    # ------------------------------------------------------------------
    def _clear_empty_actions(self) -> None:
        while self._empty_actions.count():
            child = self._empty_actions.takeAt(0)
            w = child.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _show_empty_state(self) -> None:
        self._context_card.hide()
        self._feedback_card.hide()
        self._actions_wrap.hide()
        self._progress_badge.setText("0 / 0")
        self.board.board = chess.Board()
        self.board.last_move = None
        self.board.set_best_move(None)
        self.board.set_premove_squares(None)
        self.board.set_interactive(False)
        self.board.svg_widget.update()
        self._update_session_stats()

        self._clear_empty_actions()
        report = self._report
        if report is None or report.total_games == 0:
            self._empty_title.setText(tr("play.retry.empty.no_games.title"))
            self._empty_body.setText(tr("play.retry.empty.no_games.body"))
            self._empty_actions.addWidget(
                Button(
                    tr("play.hub.mode.engine.cta"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=self.play_engine_requested.emit,
                )
            )
            self._empty_actions.addWidget(
                Button(
                    tr("play.retry.action.go_history"),
                    variant=ButtonVariant.HOLLOW,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=self.open_history_requested.emit,
                )
            )
        elif report.analyzed_games == 0:
            self._empty_title.setText(tr("play.retry.empty.no_analyzed.title"))
            self._empty_body.setText(
                tr("play.retry.empty.no_analyzed.body", count=report.unanalyzed_games)
            )
            self._empty_actions.addWidget(
                Button(
                    tr("play.retry.action.go_history"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=self.open_history_requested.emit,
                )
            )
        elif not report.has_usernames:
            self._empty_title.setText(tr("play.retry.empty.no_username.title"))
            self._empty_body.setText(tr("play.puzzle.empty.no_username.body"))
        elif self.chk_hide_solved.isChecked() and report.items:
            has_unsolved = any(
                item.item_key not in self.progress_store.solved_puzzle_keys()
                for item in report.items
            )
            if has_unsolved:
                self._empty_title.setText(tr("play.puzzle.empty.filter_narrow.title"))
                self._empty_body.setText(tr("play.puzzle.empty.filter_narrow.body"))
                self._empty_actions.addWidget(
                    Button(
                        tr("play.puzzle.action.show_all"),
                        variant=ButtonVariant.PRIMARY,
                        size=ButtonSize.SM,
                        full_width=True,
                        on_click=self._reset_filters,
                    )
                )
            else:
                self._empty_title.setText(tr("play.puzzle.empty.all_solved.title"))
                self._empty_body.setText(tr("play.puzzle.empty.all_solved.body"))
                self._empty_actions.addWidget(
                    Button(
                        tr("play.puzzle.action.show_solved"),
                        variant=ButtonVariant.PRIMARY,
                        size=ButtonSize.SM,
                        full_width=True,
                        on_click=lambda: self.chk_hide_solved.setChecked(False),
                    )
                )
        elif report.items:
            self._empty_title.setText(tr("play.puzzle.empty.filter_narrow.title"))
            self._empty_body.setText(tr("play.puzzle.empty.filter_narrow.body"))
            self._empty_actions.addWidget(
                Button(
                    tr("play.puzzle.action.show_all"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=self._reset_filters,
                )
            )
        else:
            self._empty_title.setText(tr("play.puzzle.empty.none.title"))
            self._empty_body.setText(tr("play.puzzle.empty.none.body"))
        self._empty_card.show()

    def _reset_filters(self) -> None:
        self.source_control.set_value("all")
        self.difficulty_control.set_value("all")
        self.theme_select.set_current_value("all")
        self._apply_filters()

    def _show_session_summary(self) -> None:
        stats = self.progress_store.puzzle_stats()
        acc = (
            f"{(self._session_first_try / self._session_attempted) * 100.0:.0f}%"
            if self._session_attempted > 0
            else "—"
        )
        desc = tr(
            "play.puzzle.summary.body",
            solved=self._session_solved,
            total=len(self._queue),
            accuracy=acc,
            best_streak=stats.best_streak,
        )
        manager = OverlayManager.for_window(self)
        card = manager.create_card(
            title=tr("play.puzzle.summary.title"),
            description=desc,
            max_width=440,
            minimum_width=340,
        )
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 4, 0, 0)
        layout.setSpacing(8)

        def _close_and(fn) -> None:
            manager.close_top()
            fn()

        if self._remaining_pool:
            batch_size = self._batch_size()
            next_batch = self._remaining_pool[:batch_size]
            remaining_count = len(self._remaining_pool)

            def _start_next() -> None:
                self._remaining_pool = self._remaining_pool[batch_size:]
                self._start_queue(next_batch)

            layout.addWidget(
                Button(
                    tr("play.retry.summary.next_batch", count=remaining_count),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.MD,
                    full_width=True,
                    on_click=lambda: _close_and(_start_next),
                )
            )
        if self._session_missed:
            missed = list(self._session_missed)
            layout.addWidget(
                Button(
                    tr("play.retry.summary.retry_missed"),
                    variant=(
                        ButtonVariant.HOLLOW
                        if self._remaining_pool
                        else ButtonVariant.PRIMARY
                    ),
                    size=ButtonSize.MD,
                    full_width=True,
                    on_click=lambda: _close_and(lambda: self._start_queue(missed)),
                )
            )
        layout.addWidget(
            Button(
                tr("play.retry.summary.restart"),
                variant=(
                    ButtonVariant.HOLLOW
                    if (self._session_missed or self._remaining_pool)
                    else ButtonVariant.PRIMARY
                ),
                size=ButtonSize.MD,
                full_width=True,
                on_click=lambda: _close_and(
                    lambda: self._start_queue(list(self._queue))
                ),
            )
        )
        layout.addWidget(
            Button(
                tr("play.retry.summary.back_hub"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.MD,
                full_width=True,
                on_click=lambda: _close_and(self.back_requested.emit),
            )
        )
        card.set_content(content)
        manager.open(card)
