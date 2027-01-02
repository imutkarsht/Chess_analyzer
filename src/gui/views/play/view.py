# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn lazy page hosting Hub, Setup, Active Match, and Result Overlay."""

from __future__ import annotations

import random
import time
import uuid

import chess
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.backend.play import (
    EngineMatchDriver,
    GameSetup,
    OngoingGameSnapshot,
    OngoingSessionStore,
    PlayProgressStore,
    PlaySession,
    PositionSource,
    SessionResult,
)
from src.backend.storage.pgn_parser import PGNParser
from src.gui.analysis.moves.view import MoveListEntry, MoveListView
from src.gui.board import Board, BoardConfig, BoardPanel
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Label,
    OverlayManager,
    StatusBadge,
    TextRole,
    ToastManager,
)
from src.gui.components.feedback.status_badge import BadgeSize, BadgeVariant
from src.gui.styles import Styles
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.gui.views.play.clock_controller import ClockController, format_clock_ms
from src.gui.views.play.hub import PlayHub
from src.gui.views.play.position_editor import PositionEditorPanel
from src.gui.views.play.puzzle_panel import PuzzlePanel
from src.gui.views.play.retry_panel import RetryMistakesPanel
from src.gui.views.play.setup_panel import PlaySetupPanel
from src.i18n import tr
from src.utils.logger import logger
from src.workers.play import EnginePlayReply, EnginePlayWorker

_IDX_HUB = 0
_IDX_SETUP = 1
_IDX_GAME = 2
_IDX_EDITOR = 3
_IDX_RETRY = 4
_IDX_PUZZLES = 5


class PlayView(QWidget):
    """Unified Play & Learn shell (Play vs Engine, Retry Mistakes, Puzzles)."""

    analyze_pgn_requested = pyqtSignal(str)
    history_changed = pyqtSignal()
    open_history_requested = pyqtSignal()
    open_engine_history_requested = pyqtSignal()
    open_analysis_move_requested = pyqtSignal(str, int, str, str)

    def __init__(
        self,
        *,
        engine_path: str = "stockfish",
        config_manager=None,
        history_manager=None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.engine_path = engine_path
        self.config_manager = config_manager
        self.history_manager = history_manager
        self._store = OngoingSessionStore()
        self._progress_store = PlayProgressStore()

        self._session: PlaySession | None = None
        self._setup: GameSetup | None = None
        self._session_id: str | None = None
        self._player_color: chess.Color = chess.WHITE
        self._engine_thinking = False
        self._analysis_locked = False
        self._last_eval_cp: int | None = None
        self._last_eval_mate: int | None = None
        self._active_request_id = 0
        self._worker: EnginePlayWorker | None = None
        self._last_result: SessionResult | None = None
        self._saved_current_result = False
        self._premove: tuple[int, int] | None = None
        self._premove_from: int | None = None

        self.clock = ClockController(self)
        self.clock.updated.connect(self._on_clock_updated)
        self.clock.flagged.connect(self._on_clock_flagged)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.stack = QStackedWidget(self)
        outer.addWidget(self.stack, 1)

        # 0: Hub
        self.hub = PlayHub(self)
        self.hub.play_engine_requested.connect(self.open_setup)
        self.hub.retry_mistakes_requested.connect(self.open_retry_mistakes)
        self.hub.retry_game_requested.connect(
            lambda gid: self.open_retry_mistakes(game_id=gid)
        )
        self.hub.puzzles_requested.connect(self.open_puzzles)
        self.hub.puzzle_theme_requested.connect(
            lambda t: self.open_puzzles(theme=t)
        )
        self.hub.resume_session_requested.connect(self.resume_ongoing)
        self.hub.dismiss_session_requested.connect(self.dismiss_ongoing)
        self.hub.open_engine_history_requested.connect(
            self.open_engine_history_requested.emit
        )
        self.hub.open_game_requested.connect(
            lambda gid: self.open_analysis_move_requested.emit(gid, -1, "", "")
        )
        self.stack.addWidget(self.hub)

        # 1: Setup
        self.setup_panel = PlaySetupPanel(self, config_manager=config_manager)
        self.setup_panel.back_requested.connect(self.show_hub)
        self.setup_panel.start_requested.connect(self.start_match)
        self.setup_panel.custom_position_requested.connect(self.open_editor)
        self.stack.addWidget(self.setup_panel)

        # 2: Active Game
        self._game_page = self._build_game_page()
        self.stack.addWidget(self._game_page)

        # 3: Position Editor
        self.editor_panel = PositionEditorPanel(self)
        self.editor_panel.back_requested.connect(self.open_setup)
        self.editor_panel.apply_requested.connect(self._on_editor_applied)
        self.stack.addWidget(self.editor_panel)

        # 4: Retry Your Mistakes
        self.retry_panel = RetryMistakesPanel(
            config_manager=config_manager,
            history_manager=history_manager,
            progress_store=self._progress_store,
            parent=self,
        )
        self.retry_panel.back_requested.connect(self.show_hub)
        self.retry_panel.play_engine_requested.connect(self.open_setup)
        self.retry_panel.open_history_requested.connect(self.open_history_requested.emit)
        self.retry_panel.open_analysis_move_requested.connect(
            self.open_analysis_move_requested.emit
        )
        self.retry_panel.progress_changed.connect(self._refresh_hub_stats)
        self.stack.addWidget(self.retry_panel)

        # 5: Puzzles from Your Games
        self.puzzle_panel = PuzzlePanel(
            config_manager=config_manager,
            history_manager=history_manager,
            progress_store=self._progress_store,
            parent=self,
        )
        self.puzzle_panel.back_requested.connect(self.show_hub)
        self.puzzle_panel.play_engine_requested.connect(self.open_setup)
        self.puzzle_panel.play_position_requested.connect(
            lambda fen, c960: self.load_handoff_position(
                fen, source=PositionSource.CUSTOM, chess960=c960
            )
        )
        self.puzzle_panel.open_history_requested.connect(
            self.open_history_requested.emit
        )
        self.puzzle_panel.open_analysis_move_requested.connect(
            self.open_analysis_move_requested.emit
        )
        self.puzzle_panel.progress_changed.connect(self._refresh_hub_stats)
        self.stack.addWidget(self.puzzle_panel)

        self.refresh_hub()

    # ------------------------------------------------------------------
    # UI builders
    # ------------------------------------------------------------------
    def _build_game_page(self) -> QWidget:
        page = QWidget(self)
        page.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(page)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Shared single-line header bar matching Explorer
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 6, 20, 6)
        header_layout.setSpacing(10)
        header_layout.addWidget(
            Label(tr("play.hub.mode.engine.title"), role=TextRole.SUBHEADING, weight=700)
        )
        self._status_badge = StatusBadge(
            tr("play.game.status.your_turn"),
            tone="engine_ready",
            size=BadgeSize.SM,
        )
        header_layout.addWidget(self._status_badge)
        header_layout.addStretch(1)
        self.btn_flip = Button(
            tr("play.game.action.flip"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            on_click=self._flip_board,
        )
        header_layout.addWidget(self.btn_flip)
        self.btn_exit = Button(
            tr("play.game.action.exit"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            on_click=self._exit_to_hub,
        )
        header_layout.addWidget(self.btn_exit)
        outer.addWidget(header_bar)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(2)

        # Left: expanding BoardPanel so player/clock rows hug the square board edge
        left_panel = QWidget()
        Styles.apply_background(left_panel)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(12, 12, 8, 12)
        left_layout.setSpacing(0)

        opp_row_widget = QWidget()
        opp_row = QHBoxLayout(opp_row_widget)
        opp_row.setContentsMargins(4, 0, 4, 0)
        opp_row.setSpacing(8)
        self._opp_name = Label(
            tr("play.game.engine_name"), role=TextRole.SUBHEADING, weight=700
        )
        self._opp_elo = StatusBadge("", tone="neutral", size=BadgeSize.SM, mono=True)
        self._opp_elo.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._opp_clock = StatusBadge(
            "00:00",
            tone="neutral",
            variant=BadgeVariant.OUTLINE,
            size=BadgeSize.MD,
            mono=True,
        )
        self._opp_clock.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        opp_row.addWidget(self._opp_name, 0, Qt.AlignmentFlag.AlignVCenter)
        opp_row.addWidget(self._opp_elo, 0, Qt.AlignmentFlag.AlignVCenter)
        opp_row.addStretch(1)
        opp_row.addWidget(self._opp_clock, 0, Qt.AlignmentFlag.AlignVCenter)

        usr_row_widget = QWidget()
        usr_row = QHBoxLayout(usr_row_widget)
        usr_row.setContentsMargins(4, 0, 4, 0)
        usr_row.setSpacing(8)
        self._usr_name = Label(
            tr("play.game.you"), role=TextRole.SUBHEADING, weight=700
        )
        self._usr_clock = StatusBadge(
            "00:00",
            tone="accent",
            size=BadgeSize.MD,
            mono=True,
        )
        self._usr_clock.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        usr_row.addWidget(self._usr_name, 0, Qt.AlignmentFlag.AlignVCenter)
        usr_row.addStretch(1)
        usr_row.addWidget(self._usr_clock, 0, Qt.AlignmentFlag.AlignVCenter)

        self.board = Board(
            BoardConfig(
                interactive=True,
                show_eval_bar=False,
                show_best_move_arrow=False,
            )
        )
        self.board.move_made.connect(self._on_board_move_made)
        self.board.premove_requested.connect(self._on_premove_requested)
        self.board.premove_cleared.connect(self._clear_premove)
        self.board_panel = BoardPanel(self.board, usr_row_widget, opp_row_widget)
        left_layout.addWidget(self.board_panel, 1)
        splitter.addWidget(left_panel)

        # Right rail (flat layout matching Explorer — no nested box around MoveListView)
        right_panel = QWidget()
        Styles.apply_background(right_panel)
        right_panel.setMinimumWidth(340)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(12, 12, 16, 12)
        right_layout.setSpacing(10)

        right_layout.addWidget(
            Label(tr("play.game.moves"), role=TextRole.BODY_LARGE, weight=700)
        )

        self.move_list = MoveListView(variant="explorer")
        right_layout.addWidget(self.move_list, 1)

        btn_row = QHBoxLayout()
        btn_row.setContentsMargins(0, 4, 0, 0)
        btn_row.setSpacing(8)
        self.btn_takeback = Button(
            tr("play.game.action.takeback"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.MD,
            full_width=True,
            on_click=self.takeback,
        )
        self.btn_hint = Button(
            tr("play.game.action.hint"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.MD,
            full_width=True,
            on_click=self._notify_coming_soon,
        )
        self.btn_hint.hide()
        self.btn_resign = Button(
            tr("play.game.action.abort"),
            variant=ButtonVariant.DANGER,
            size=ButtonSize.MD,
            full_width=True,
            on_click=self._on_resign_or_abort,
        )
        btn_row.addWidget(self.btn_takeback, 1)
        btn_row.addWidget(self.btn_hint, 1)
        btn_row.addWidget(self.btn_resign, 1)
        right_layout.addLayout(btn_row)
        splitter.addWidget(right_panel)

        splitter.setSizes([720, 420])
        outer.addWidget(splitter, 1)
        return page

    def _show_result_overlay(self, result: SessionResult) -> None:
        if result.winner is None:
            title = tr("play.result.draw")
        elif result.winner == self._player_color:
            title = tr("play.result.victory")
        else:
            title = tr("play.result.defeat")

        manager = OverlayManager.for_window(self)
        card = manager.create_card(
            title=title,
            description=result.description,
            max_width=460,
            minimum_width=360,
        )
        self._last_result_card = card

        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setSpacing(8)

        def _close_and(fn) -> None:
            manager.close_top()
            fn()

        btn_rematch = Button(
            tr("play.result.rematch"),
            variant=ButtonVariant.PRIMARY,
            size=ButtonSize.MD,
            full_width=True,
            on_click=lambda: _close_and(self._rematch),
        )
        btn_swap = Button(
            tr("play.result.swap_colors"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.MD,
            full_width=True,
            on_click=lambda: _close_and(self._swap_colors),
        )
        btn_analyze = Button(
            tr("play.result.analyze"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.MD,
            full_width=True,
            on_click=lambda: _close_and(self._analyze_result),
        )
        grid.addWidget(btn_rematch, 0, 0)
        grid.addWidget(btn_swap, 0, 1)
        if self._saved_current_result:
            self._btn_save_history = None
            grid.addWidget(btn_analyze, 1, 0, 1, 2)
        else:
            self._btn_save_history = Button(
                tr("play.result.save_history"),
                variant=ButtonVariant.HOLLOW,
                size=ButtonSize.MD,
                full_width=True,
                on_click=self._save_result_to_history,
            )
            grid.addWidget(btn_analyze, 1, 0)
            grid.addWidget(self._btn_save_history, 1, 1)
        card.set_content(content)
        manager.open(card)

    # ------------------------------------------------------------------
    # Navigation & external hooks
    # ------------------------------------------------------------------
    def show_hub(self) -> None:
        self.refresh_hub()
        self.stack.setCurrentIndex(_IDX_HUB)

    def open_setup(self) -> None:
        self.setup_panel.set_engine_available(bool(self.engine_path))
        if self.setup_panel._source is PositionSource.INITIAL:
            self.setup_panel.apply_defaults_from_config()
        self.setup_panel.position_control.set_value(
            "custom" if self.setup_panel._source is PositionSource.CUSTOM else "initial",
            emit=False,
        )
        self.stack.setCurrentIndex(_IDX_SETUP)

    def open_editor(self, fen: str = chess.STARTING_FEN, chess960: bool = False) -> None:
        self.editor_panel.load_fen(fen, chess960=chess960)
        self.stack.setCurrentIndex(_IDX_EDITOR)

    def open_retry_mistakes(self, *, game_id: str | None = None) -> None:
        self.retry_panel.reload_corpus(game_id=game_id)
        self.stack.setCurrentIndex(_IDX_RETRY)

    def open_puzzles(
        self,
        *,
        game_id: str | None = None,
        theme: str | None = None,
    ) -> None:
        self.puzzle_panel.reload_corpus(game_id=game_id, theme=theme)
        self.stack.setCurrentIndex(_IDX_PUZZLES)

    def _on_editor_applied(self, fen: str, chess960: bool) -> None:
        self.setup_panel.load_position(
            fen, source=PositionSource.CUSTOM, chess960=chess960
        )
        self.open_setup()

    def load_handoff_position(
        self,
        fen: str,
        *,
        source: PositionSource,
        chess960: bool = False,
    ) -> None:
        self.setup_panel.load_position(fen, source=source, chess960=chess960)
        self.open_setup()

    def invalidate_puzzle_cache(self) -> None:
        """Invalidate cached puzzle indexes after history or stats-inclusion changes."""
        if hasattr(self, "puzzle_panel"):
            self.puzzle_panel.invalidate_corpus()
        else:
            self._progress_store.invalidate_puzzle_index()

    def on_data_reset(self) -> None:
        """Clear cached puzzle corpora and refresh the Hub after Reset All Data."""
        self.invalidate_puzzle_cache()
        self.refresh_hub()

    def refresh_hub(self) -> None:
        self.hub.set_ongoing_sessions(self._store.list_summaries())
        self._refresh_engine_record()
        self._refresh_hub_stats()

    def _refresh_hub_stats(self) -> None:
        m_stats = self._progress_store.mistake_stats()
        p_stats = self._progress_store.puzzle_stats()
        mistakes_txt = str(m_stats.fixed_count) if m_stats.fixed_count > 0 else "—"
        mistakes_sub = (
            tr("play.hub.sub.first_try", count=m_stats.first_try_count)
            if m_stats.attempted_count > 0
            else ""
        )
        puzzles_txt = str(p_stats.solved_count) if p_stats.solved_count > 0 else "—"
        puzzles_sub = (
            tr(
                "play.hub.sub.streak",
                streak=p_stats.streak,
                best=p_stats.best_streak,
            )
            if p_stats.best_streak > 0
            else ""
        )
        total_att = m_stats.attempted_count + p_stats.attempted_count
        total_ft = m_stats.first_try_count + p_stats.first_try_count
        acc_txt = f"{(total_ft / total_att) * 100.0:.0f}%" if total_att > 0 else "—"
        m_acc = m_stats.accuracy_pct
        p_acc = p_stats.accuracy_pct
        if m_acc is not None and p_acc is not None:
            acc_sub = tr(
                "play.hub.sub.accuracy_both",
                mistakes=f"{m_acc:.0f}%",
                puzzles=f"{p_acc:.0f}%",
            )
        elif m_acc is not None:
            acc_sub = tr("play.hub.sub.accuracy_mistakes", mistakes=f"{m_acc:.0f}%")
        elif p_acc is not None:
            acc_sub = tr("play.hub.sub.accuracy_puzzles", puzzles=f"{p_acc:.0f}%")
        else:
            acc_sub = ""
        self.hub.set_stats(
            mistakes=mistakes_txt,
            mistakes_sub=mistakes_sub,
            puzzles=puzzles_txt,
            puzzles_sub=puzzles_sub,
            accuracy=acc_txt,
            accuracy_sub=acc_sub,
        )
        theme_counts, total_puzzles, solved_by_theme = (
            self._progress_store.puzzle_theme_summary()
        )
        self.hub.set_puzzle_themes(
            theme_counts,
            total_puzzles=total_puzzles,
            solved_by_theme=solved_by_theme,
        )

    def _refresh_engine_record(self) -> None:
        if self.history_manager is None:
            self.hub.set_activity(analyzed_games=[], engine_games=[])
            return
        try:
            games = self.history_manager.get_game_summaries()
        except Exception as exc:
            logger.warning("Failed to load engine match record: %s", exc)
            return
        wins = draws = losses = 0
        best_win_elo: int | None = None
        by_opponent: dict[str, list[int]] = {}
        analyzed_recent: list[dict] = []
        engine_recent: list[dict] = []
        for g in games:
            status = str(g.get("analysis_status") or "").strip().lower()
            if status == "completed" and len(analyzed_recent) < 25:
                analyzed_recent.append(g)
            src = str(g.get("source") or "").lower()
            white = str(g.get("white") or "")
            black = str(g.get("black") or "")
            is_engine = src == "chessanalyzer" or white.startswith("Stockfish") or black.startswith("Stockfish")
            if not is_engine:
                continue
            if len(engine_recent) < 4:
                engine_recent.append(g)
            opp_name = black if black.startswith("Stockfish") else white
            opp_key = opp_name or tr("play.game.engine_name")
            bucket = by_opponent.setdefault(opp_key, [0, 0, 0])
            res = str(g.get("result") or "")
            if res == "1/2-1/2":
                draws += 1
                bucket[1] += 1
            elif res in ("1-0", "0-1"):
                white_is_user = not white.startswith("Stockfish")
                user_won = (res == "1-0" and white_is_user) or (
                    res == "0-1" and not white_is_user
                )
                if user_won:
                    wins += 1
                    bucket[0] += 1
                    elo_tokens = [tok for tok in opp_key.split() if tok.isdigit()]
                    if elo_tokens:
                        elo_val = int(elo_tokens[-1])
                        if best_win_elo is None or elo_val > best_win_elo:
                            best_win_elo = elo_val
                else:
                    losses += 1
                    bucket[2] += 1
        if wins or draws or losses:
            rec_sub = (
                tr("play.hub.sub.best_win", elo=best_win_elo)
                if best_win_elo is not None
                else ""
            )
            self.hub.set_stats(
                record=f"{wins}W · {draws}D · {losses}L",
                record_sub=rec_sub,
            )
        else:
            self.hub.set_stats(record="—", record_sub="")

        elo_records = sorted(
            ((k, v[0], v[1], v[2]) for k, v in by_opponent.items()),
            key=lambda row: (-(row[1] + row[2] + row[3]), row[0]),
        )
        self.hub.set_elo_records(elo_records)
        game_progress = self._progress_store.game_progress_map()
        missing_totals: dict[str, int] = {}
        for gid, prog in game_progress.items():
            if prog.get("attempted", 0) > 0 and prog.get("total", 0) <= 0:
                try:
                    ga = self.history_manager.get_game_analysis(gid)
                except Exception:
                    continue
                if ga is not None:
                    count = self._count_user_mistakes(ga)
                    if count > 0:
                        missing_totals[gid] = count
                        prog["total"] = count
        if missing_totals:
            self._progress_store.record_game_totals(missing_totals)

        self.hub.set_activity(
            analyzed_games=analyzed_recent,
            engine_games=engine_recent,
            game_progress=game_progress,
        )

    def _count_user_mistakes(self, game) -> int:
        from src.backend.analysis.metrics.filters import get_user_color

        meta = getattr(game, "metadata", None)
        if meta is None:
            return 0
        users: set[str] = set()
        if self.config_manager is not None:
            for key in ("chesscom_username", "lichess_username"):
                val = str(self.config_manager.get(key) or "").strip().lower()
                if val:
                    users.add(val)
        source = str(getattr(meta, "source", "") or "").strip().lower()
        if source == "chessanalyzer":
            users.add("you")
        matched = get_user_color(
            {
                "white": str(getattr(meta, "white", "") or ""),
                "black": str(getattr(meta, "black", "") or ""),
            },
            users,
        )
        if matched is None:
            return 0
        want_white = matched == "white"
        drillable = {"Blunder", "Mistake", "Miss", "Inaccuracy"}
        count = 0
        for idx, move in enumerate(getattr(game, "moves", ()) or ()):
            if getattr(move, "is_book_move", False):
                continue
            if str(getattr(move, "classification", "") or "") not in drillable:
                continue
            fen_before = str(getattr(move, "fen_before", "") or "").strip()
            parts = fen_before.split()
            is_white = (parts[1] == "w") if len(parts) >= 2 else ((idx % 2) == 0)
            if is_white == want_white:
                count += 1
        return count

    def set_engine_path(self, path: str) -> None:
        self.engine_path = path
        if self._worker is not None:
            self._worker.set_engine_path(path)
        self.setup_panel.set_engine_available(bool(path))

    def set_analysis_locked(self, locked: bool) -> None:
        self._analysis_locked = bool(locked)
        if self._session is None or self._session.is_ended:
            return
        if locked:
            self.clock.pause()
            self._session.set_paused(True)
            self._cancel_engine_request()
            self._sync_ui()
        else:
            self._session.set_paused(False)
            self.clock.resume()
            self._sync_ui()
            self._maybe_request_engine_move()

    def on_page_hidden(self) -> None:
        """Pause clock and persist snapshot when switching away from Play."""
        if self._session is not None and self._session.is_active:
            self.clock.pause()
            self._session.set_paused(True)
            self._persist_ongoing()

    def on_page_shown(self) -> None:
        if self._session is not None and self._session.is_active and not self._analysis_locked:
            self._session.set_paused(False)
            self.clock.resume()
            self._sync_ui()
        else:
            self.refresh_hub()

    def shutdown(self) -> None:
        self.clock.stop()
        if hasattr(self, "retry_panel"):
            self.retry_panel.shutdown()
        if hasattr(self, "puzzle_panel"):
            self.puzzle_panel.shutdown()
        if self._session is not None and self._session.is_active and self._session.board.move_stack:
            self._persist_ongoing()
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.stop(wait=True)
            remove_worker(worker)

    # ------------------------------------------------------------------
    # Match lifecycle
    # ------------------------------------------------------------------
    def start_match(
        self,
        setup: GameSetup,
        *,
        session_id: str | None = None,
        moves_uci: tuple[str, ...] = (),
        white_remaining_ms: int | None = None,
        black_remaining_ms: int | None = None,
        resolved_color: chess.Color | None = None,
    ) -> None:
        self._cancel_engine_request()
        self._setup = setup
        self._session_id = session_id or uuid.uuid4().hex
        if resolved_color is not None:
            self._player_color = resolved_color
        elif setup.player_color is None:
            self._player_color = random.choice((chess.WHITE, chess.BLACK))
        else:
            self._player_color = setup.player_color

        driver = EngineMatchDriver(
            player_color=self._player_color,
            allow_takebacks=setup.allow_takebacks,
        )
        self._session = PlaySession(
            starting_fen=setup.starting_fen,
            chess960=setup.chess960,
            driver=driver,
            moves_uci=moves_uci,
        )
        self._last_eval_cp = None
        self._last_eval_mate = None
        self._last_result = None
        self._saved_current_result = False
        self._clear_premove()

        self.board.is_flipped = self._player_color is chess.BLACK
        self.board_panel.set_flipped(False)
        self.board.is_chess960 = setup.chess960
        self.btn_takeback.setVisible(setup.allow_takebacks)
        self.btn_hint.setVisible(False)
        self.board._show_eval_bar = bool(setup.show_eval_bar)
        self.board._eval_bar_host_visible = bool(setup.show_eval_bar)
        self.board._apply_eval_bar_visibility()
        if setup.show_eval_bar:
            self.board.eval_bar.set_eval(cp=0)

        opp_elo = str(setup.strength.elo) if setup.strength.elo is not None else "Max"
        self._opp_elo.setText(opp_elo)
        self._usr_name.setText(self._user_display_name())

        self.clock.configure(
            setup.clock,
            white_remaining_ms=white_remaining_ms,
            black_remaining_ms=black_remaining_ms,
        )
        self._opp_clock.setVisible(setup.clock.enabled)
        self._usr_clock.setVisible(setup.clock.enabled)
        self.stack.setCurrentIndex(_IDX_GAME)
        self._sync_board_and_moves()
        self._sync_ui()

        if self._session.is_ended:
            self._finalize_match()
            return
        if setup.clock.enabled:
            self.clock.start_turn(self._session.board.turn)
        self._maybe_request_engine_move()

    def resume_ongoing(self, session_id: str) -> None:
        snap = self._store.load_snapshot(session_id)
        if snap is None:
            self.refresh_hub()
            return
        try:
            self.start_match(
                snap.setup,
                session_id=snap.session_id,
                moves_uci=snap.moves_uci,
                white_remaining_ms=snap.white_remaining_ms,
                black_remaining_ms=snap.black_remaining_ms,
                resolved_color=snap.resolved_player_color,
            )
        except Exception as exc:
            logger.warning("Could not resume ongoing session %s: %s", session_id, exc)
            self._store.delete_snapshot(session_id)
            self.refresh_hub()

    def dismiss_ongoing(self, session_id: str) -> None:
        self._store.delete_snapshot(session_id)
        self.refresh_hub()

    def _ensure_worker(self) -> EnginePlayWorker:
        if self._worker is None:
            worker = EnginePlayWorker(self.engine_path)
            worker.reply_ready.connect(self._on_engine_reply)
            worker.failed.connect(self._on_engine_error)
            register_worker(worker)
            self._worker = worker
        return self._worker

    def _cancel_engine_request(self) -> None:
        self._active_request_id += 1
        self._engine_thinking = False
        self._clear_premove()
        if self._worker is not None:
            self._worker.cancel()

    def _clear_premove(self) -> None:
        self._premove = None
        self._premove_from = None
        if hasattr(self, "board"):
            self.board.set_premove_squares(None)

    def _on_premove_requested(self, from_sq: int, to_sq: int) -> None:
        if (
            self._session is None
            or self._setup is None
            or not self._setup.allow_premoves
            or not self._engine_thinking
            or self._session.is_ended
            or from_sq == to_sq
        ):
            return
        piece = self._session.board.piece_at(from_sq)
        if piece is None or piece.color != self._player_color:
            return
        self._premove = (from_sq, to_sq)
        self._premove_from = None
        self.board.set_premove_squares((from_sq, to_sq))

    def _try_execute_premove(self) -> bool:
        if self._session is None or self._premove is None:
            return False
        from_sq, to_sq = self._premove
        self._clear_premove()
        piece = self._session.board.piece_at(from_sq)
        if piece is None or piece.color != self._player_color:
            return False
        promotion = None
        if piece.piece_type == chess.PAWN and chess.square_rank(to_sq) in (0, 7):
            promotion = chess.QUEEN
        candidate = chess.Move(from_sq, to_sq, promotion=promotion)
        if candidate not in self._session.board.legal_moves:
            return False
        action = self._session.submit_user_move(candidate)
        if not action.accepted:
            return False
        self.clock.complete_move(self._player_color)
        self._sync_board_and_moves()
        if action.session_ended:
            self._finalize_match()
            return True
        self._persist_ongoing()
        self._sync_ui()
        if action.request_engine_reply:
            self._maybe_request_engine_move()
        return True

    def _maybe_request_engine_move(self) -> None:
        if (
            self._session is None
            or self._setup is None
            or self._session.is_ended
            or self._analysis_locked
        ):
            return
        if self._session.board.turn == self._player_color:
            return
        worker = self._ensure_worker()
        self._engine_thinking = True
        self._active_request_id = worker.request_move(
            fen=self._session.board.fen(),
            chess960=self._setup.chess960,
            strength=self._setup.strength,
            starting_fen=self._session.starting_fen,
            moves_uci=self._session.moves_uci(),
        )
        self._sync_ui()

    def _on_board_move_made(self, _fen: str) -> None:
        if self._session is None or self._session.is_ended or self._engine_thinking:
            return
        if not self.board.board.move_stack:
            return
        played = self.board.board.move_stack[-1]
        action = self._session.submit_user_move(played)
        if not action.accepted:
            self._sync_board_and_moves()
            return
        self.clock.complete_move(self._player_color)
        self._sync_board_and_moves()
        if action.session_ended:
            self._finalize_match()
            return
        self._persist_ongoing()
        self._sync_ui()
        if action.request_engine_reply:
            self._maybe_request_engine_move()

    def _on_engine_reply(self, reply: EnginePlayReply) -> None:
        if (
            self._session is None
            or self._session.is_ended
            or reply.request_id != self._active_request_id
        ):
            return
        self._last_eval_cp = reply.score_cp
        self._last_eval_mate = reply.score_mate
        if self._setup is not None and self._setup.show_eval_bar:
            self.board.eval_bar.set_eval(cp=reply.score_cp, mate=reply.score_mate)

        def _commit() -> None:
            if (
                self._session is None
                or self._session.is_ended
                or reply.request_id != self._active_request_id
            ):
                return
            self._engine_thinking = False
            if not self._session.apply_engine_move(reply.uci):
                logger.warning("Engine returned illegal move UCI: %s", reply.uci)
                self.clock.pause()
                ToastManager.error(
                    self, tr("play.game.toast.engine_error", error=reply.uci)
                )
                self._sync_ui()
                return
            self.clock.complete_move(not self._player_color)
            if self._session.is_ended:
                self._sync_board_and_moves()
                self._finalize_match()
                return
            if self._try_execute_premove():
                return
            self._sync_board_and_moves()
            self._persist_ongoing()
            self._sync_ui()

        # Execute immediately when a premove is queued or clock is low.
        active_ms = self.clock.remaining_ms(not self._player_color)
        if self._premove is not None or (active_ms is not None and active_ms < 15_000):
            _commit()
        else:
            QTimer.singleShot(250, _commit)

    def _on_engine_error(self, message: str) -> None:
        self._engine_thinking = False
        self.clock.pause()
        ToastManager.error(self, tr("play.game.toast.engine_error", error=message))
        self._sync_ui()

    def takeback(self) -> None:
        if self._session is None or self._session.is_ended:
            return
        busy = self._engine_thinking
        self._cancel_engine_request()
        popped = self._session.takeback(engine_busy=busy)
        if popped:
            self._sync_board_and_moves()
            self._persist_ongoing()
            if self._setup is not None and self._setup.clock.enabled:
                self.clock.start_turn(self._session.board.turn)
            self._sync_ui()
            if self._session.board.turn != self._player_color:
                self._maybe_request_engine_move()

    def _on_resign_or_abort(self) -> None:
        if self._session is None or self._session.is_ended:
            return
        if len(self._session.board.move_stack) < 2:
            self._cancel_engine_request()
            self.clock.stop()
            if self._session_id:
                self._store.delete_snapshot(self._session_id)
            self._session = None
            self.show_hub()
            return
        self._cancel_engine_request()
        self._session.resign(self._player_color)
        self._finalize_match()

    def _exit_to_hub(self) -> None:
        if self._session is not None and self._session.is_active and self._session.board.move_stack:
            self.clock.pause()
            self._persist_ongoing()
        else:
            self.clock.stop()
        self._cancel_engine_request()
        self.show_hub()

    def _flip_board(self) -> None:
        self.board.is_flipped = not self.board.is_flipped
        self.board_panel.set_flipped(not self.board_panel._flipped)
        self.board.svg_widget.update()

    def _on_clock_updated(self, white_ms: int | None, black_ms: int | None) -> None:
        opp_ms = black_ms if self._player_color is chess.WHITE else white_ms
        usr_ms = white_ms if self._player_color is chess.WHITE else black_ms
        self._opp_clock.setText(format_clock_ms(opp_ms))
        self._usr_clock.setText(format_clock_ms(usr_ms))

    def _on_clock_flagged(self, flagged_color: chess.Color) -> None:
        if self._session is None or self._session.is_ended:
            return
        self._cancel_engine_request()
        self._session.flag(flagged_color)
        self._finalize_match()

    # ------------------------------------------------------------------
    # Completion, persistence, and handoffs
    # ------------------------------------------------------------------
    def _finalize_match(self) -> None:
        self.clock.stop()
        self._cancel_engine_request()
        if self._session is None or self._setup is None:
            return
        if self._session_id:
            self._store.delete_snapshot(self._session_id)
        opp_label = (
            f"Stockfish {self._setup.strength.elo}"
            if self._setup.strength.elo is not None
            else f"Stockfish ({self._setup.strength.label})"
        )
        white_name = self._user_display_name() if self._player_color is chess.WHITE else opp_label
        black_name = opp_label if self._player_color is chess.WHITE else self._user_display_name()
        opening = ""
        if self._setup.chess960:
            opening = "Chess960"
        elif self._setup.starting_fen != chess.STARTING_FEN:
            opening = {
                PositionSource.ANALYSIS: "From Analysis",
                PositionSource.EXPLORER: "From Explorer",
            }.get(self._setup.source, "Custom Position")
        result = self._session.build_result(
            player_color=self._player_color,
            white_name=white_name,
            black_name=black_name,
            opponent_label=opp_label,
            time_control=self._setup.clock.pgn_header(),
            opening=opening,
            final_eval_cp=self._last_eval_cp,
            final_eval_mate=self._last_eval_mate,
        )
        self._last_result = result
        if result is not None:
            auto_save = (
                bool(self.config_manager.get("play_auto_save_games", True))
                if self.config_manager is not None
                else False
            )
            if auto_save:
                self._save_result_to_history(silent=True)
            self._show_result_overlay(result)
        self._sync_ui()

    def _save_result_to_history(self, *, silent: bool = False) -> None:
        if self._last_result is None or self.history_manager is None or self._saved_current_result:
            return
        try:
            stub = PGNParser.parse_game_stub(
                self._last_result.pgn, pgn_content=self._last_result.pgn
            )
            if stub is None:
                return
            stub.metadata.source = "chessAnalyzer"
            if (
                self._setup is not None
                and self._session is not None
                and not self._setup.chess960
                and self._setup.starting_fen == chess.STARTING_FEN
                and not stub.metadata.opening
            ):
                eco, opening_name = self._detect_local_opening()
                if eco:
                    stub.metadata.eco = eco
                if opening_name:
                    stub.metadata.opening = opening_name
            self.history_manager.save_unanalyzed_games_bulk([stub])
            self._saved_current_result = True
            self._refresh_engine_record()
            btn = getattr(self, "_btn_save_history", None)
            if btn is not None:
                btn.setEnabled(False)
            self.history_changed.emit()
            if not silent:
                ToastManager.success(self, tr("play.game.toast.saved_history"))
        except Exception as exc:
            logger.error("Failed to save engine match to history: %s", exc)

    def _detect_local_opening(self) -> tuple[str | None, str | None]:
        """Look up the deepest matching ECO/opening name from the local openings DB."""
        if self._session is None:
            return None, None
        from pathlib import Path

        from src.backend.analysis.local_book import LocalBookManager
        from src.backend.analysis.opening_db import OpeningDB
        from src.utils.path_utils import get_resource_path, get_user_data_dir

        db_path = Path(get_user_data_dir()) / "openings.db"
        eco: str | None = None
        opening_name: str | None = None
        try:
            with OpeningDB(str(db_path)) as db:
                if not db.is_populated():
                    db.initialize(get_resource_path("assets/openings"))
                if not db.is_populated():
                    logger.warning("Openings DB is empty at %s", db_path)
                    return None, None
                book = LocalBookManager(db)
                replay = chess.Board(
                    self._session.starting_fen, chess960=self._session.chess960
                )
                for idx, move in enumerate(self._session.board.move_stack):
                    res = book.process_move(
                        replay.fen(), move.uci(), (idx // 2) + 1
                    )
                    if res.current_opening:
                        opening_name = res.current_opening
                    if res.current_eco:
                        eco = res.current_eco
                    replay.push(move)
                    if not res.is_book:
                        break
        except Exception as exc:
            logger.warning("Local opening lookup failed: %s", exc)
        return eco, opening_name

    def _rematch(self) -> None:
        if self._setup is not None:
            self.start_match(self._setup, resolved_color=self._player_color)

    def _swap_colors(self) -> None:
        if self._setup is not None:
            self.start_match(self._setup, resolved_color=not self._player_color)

    def _analyze_result(self) -> None:
        if self._last_result is not None:
            self.analyze_pgn_requested.emit(self._last_result.pgn)

    def _persist_ongoing(self) -> None:
        if self._session is None or self._setup is None or self._session_id is None:
            return
        if self._session.is_ended or not self._session.board.move_stack:
            return
        self._store.save_snapshot(
            OngoingGameSnapshot(
                session_id=self._session_id,
                setup=self._setup,
                resolved_player_color=self._player_color,
                moves_uci=self._session.moves_uci(),
                white_remaining_ms=self.clock.remaining_ms(chess.WHITE),
                black_remaining_ms=self.clock.remaining_ms(chess.BLACK),
                last_eval_cp=self._last_eval_cp,
                last_eval_mate=self._last_eval_mate,
                updated_at=time.time(),
            )
        )

    def _sync_board_and_moves(self) -> None:
        if self._session is None:
            return
        b = self._session.board
        self.board.board = b.copy(stack=True)
        self.board.last_move = b.peek() if b.move_stack else None
        self.board.svg_widget.update()

        replay = chess.Board(self._session.starting_fen, chess960=self._session.chess960)
        entries: list[MoveListEntry] = []
        for idx, move in enumerate(b.move_stack):
            san = replay.san(move)
            replay.push(move)
            entries.append(MoveListEntry(move_number=(idx // 2) + 1, san=san))
        self.move_list.set_entries(entries)
        self.move_list.set_current_index(len(entries) - 1 if entries else -1)

    def _sync_ui(self) -> None:
        if self._session is None:
            return
        status = self._session.status()
        can_move = (
            status.is_active
            and not status.is_paused
            and not self._engine_thinking
            and not self._analysis_locked
            and status.turn == self._player_color
        )
        can_premove = (
            status.is_active
            and not status.is_paused
            and self._engine_thinking
            and not self._analysis_locked
            and self._setup is not None
            and self._setup.allow_premoves
        )
        self.board.set_premove_mode(can_premove, self._player_color)
        self.board.set_interactive(can_move or can_premove)
        self.btn_takeback.setEnabled(
            status.is_active and self._session.driver.can_takeback(self._session.board)
        )
        self.btn_resign.setEnabled(status.is_active)
        self.btn_resign.setText(
            tr("play.game.action.abort")
            if status.ply_count < 2
            else tr("play.game.action.resign")
        )
        if not status.is_active:
            self._status_badge.setText(tr("play.game.status.ended"))
        elif self._analysis_locked:
            self._status_badge.setText(tr("play.game.status.batch_locked"))
        elif status.is_paused:
            self._status_badge.setText(tr("play.game.status.paused"))
        elif self._engine_thinking:
            self._status_badge.setText(tr("play.game.status.thinking"))
        else:
            self._status_badge.setText(tr("play.game.status.your_turn"))

    def _user_display_name(self) -> str:
        return tr("play.game.you")

    def _notify_coming_soon(self) -> None:
        ToastManager.info(self, tr("play.game.toast.coming_soon"))
