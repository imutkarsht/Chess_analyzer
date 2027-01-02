# SPDX-License-Identifier: GPL-3.0-only
"""Retry Your Mistakes drill panel reusing the shared Board and OverlayManager."""

from __future__ import annotations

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
    MistakeCorpusReport,
    MistakeItem,
    PlayProgressStore,
    extract_mistakes_from_games,
    filter_and_sort_mistakes,
    grade_mistake_attempt,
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
    Label,
    OverlayManager,
    SegmentedControl,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.components.feedback.status_badge import BadgeSize
from src.gui.styles import Styles
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.i18n import tr
from src.utils.sound_events import ILLEGAL_SOUND
from src.workers.play import MistakeCorpusWorker

SESSION_BATCH_SIZE = 20
_WRONG_FLASH_MS = 450

_SEVERITY_TONES: dict[str, str] = {
    "Blunder": "blunder",
    "Mistake": "mistake",
    "Miss": "miss",
    "Inaccuracy": "inaccuracy",
}


class RetryMistakesPanel(QWidget):
    """Interactive single-position drill over mistakes from analyzed games."""

    back_requested = pyqtSignal()
    play_engine_requested = pyqtSignal()
    open_history_requested = pyqtSignal()
    open_analysis_move_requested = pyqtSignal(str, int, str, str)  # game_id, ply, fen_before, uci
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

        self._report: MistakeCorpusReport | None = None
        self._available_by_severity: dict[str, int] = {}
        self._remaining_pool: list[MistakeItem] = []
        self._worker: MistakeCorpusWorker | None = None
        self._corpus_game_id: str | None = None
        self._queue: list[MistakeItem] = []
        self._index = 0
        self._hint_stage = 0  # 0 = none, 1 = source square, 2 = full arrow
        self._item_attempts = 0
        self._item_resolved = False
        self._item_revealed = False
        self._item_solution_uci: str | None = None
        self._reset_seq = 0
        self._session_solved = 0
        self._session_first_try = 0
        self._session_attempted = 0
        self._session_missed: list[MistakeItem] = []

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        Styles.apply_background(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Shared single-line header bar
        header_bar = QFrame()
        header_bar.setObjectName("PlayHeaderBar")
        header_layout = QHBoxLayout(header_bar)
        header_layout.setContentsMargins(20, 8, 20, 8)
        header_layout.setSpacing(10)
        header_layout.addWidget(
            Label(tr("play.retry.title"), role=TextRole.SUBHEADING, weight=700)
        )
        self._progress_badge = StatusBadge("0 / 0", tone="neutral", size=BadgeSize.SM, mono=True)
        self._progress_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        header_layout.addWidget(self._progress_badge)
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

        # Main split (matches Explorer / Play vs Engine)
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
                show_best_move_arrow=False,
                classification_overlay="none",
            )
        )
        self.board.move_made.connect(self._on_user_move_made)
        left_layout.addWidget(self.board, 1)
        self.splitter.addWidget(left_panel)

        # Right inspector rail (flat canvas layout — zero nested box-in-box cards)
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

        # Filters directly on the canvas (matching Explorer)
        sev_group = QVBoxLayout()
        sev_group.setSpacing(6)
        sev_group.addWidget(
            Label(tr("play.retry.filter.severity"), role=TextRole.CAPTION, weight=600)
        )
        self.severity_control = SegmentedControl(
            [
                (tr("play.retry.severity.blunders"), "blunders"),
                (tr("play.retry.severity.mistakes"), "blunders_mistakes"),
                (tr("play.retry.severity.all"), "all"),
            ],
            value="blunders_mistakes",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.severity_control.valueChanged.connect(lambda _v: self._apply_filters())
        sev_group.addWidget(self.severity_control)
        cl.addLayout(sev_group)

        order_group = QVBoxLayout()
        order_group.setSpacing(6)
        order_group.addWidget(
            Label(tr("play.retry.filter.order"), role=TextRole.CAPTION, weight=600)
        )
        self.order_control = SegmentedControl(
            [
                (tr("play.retry.order.worst"), "worst"),
                (tr("play.retry.order.recent"), "recent"),
            ],
            value="worst",
            size=ButtonSize.SM,
            expand_items=True,
        )
        self.order_control.valueChanged.connect(lambda _v: self._apply_filters())
        order_group.addWidget(self.order_control)
        cl.addLayout(order_group)

        toggles_row = QHBoxLayout()
        toggles_row.setSpacing(14)
        self.chk_both_sides = Checkbox(
            tr("play.retry.filter.both_sides"), variant=CheckboxVariant.COMPACT
        )
        self.chk_both_sides.toggled.connect(lambda _c: self._apply_filters())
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
        toggles_row.addWidget(self.chk_both_sides)
        toggles_row.addWidget(self.chk_hide_solved)
        toggles_row.addStretch(1)
        cl.addLayout(toggles_row)

        cl.addSpacing(2)

        # Active mistake context card (single-level Card directly on canvas)
        self._context_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        ctx = self._context_card.body_layout
        ctx.setSpacing(8)
        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        self._class_badge = StatusBadge("", tone="blunder", size=BadgeSize.SM)
        self._class_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        self._drop_badge = StatusBadge("", tone="neutral", size=BadgeSize.SM, mono=True)
        self._drop_badge.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        badge_row.addWidget(self._class_badge)
        badge_row.addWidget(self._drop_badge)
        badge_row.addStretch(1)
        ctx.addLayout(badge_row)

        self._matchup_label = Label("", role=TextRole.BODY, weight=600, wrap=True)
        self._meta_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True)
        self._prompt_label = Label(
            tr("play.retry.prompt"), role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
        )
        ctx.addWidget(self._matchup_label)
        ctx.addWidget(self._meta_label)
        ctx.addWidget(self._prompt_label)
        cl.addWidget(self._context_card)

        # Feedback / explanation card (single-level)
        self._feedback_card = Card(variant=CardVariant.DEFAULT, size=CardSize.MD)
        fb = self._feedback_card.body_layout
        fb.setSpacing(6)
        self._feedback_title = Label("", role=TextRole.BODY, weight=600, wrap=True)
        self._feedback_detail = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
        )
        fb.addWidget(self._feedback_title)
        fb.addWidget(self._feedback_detail)
        self._feedback_card.hide()
        cl.addWidget(self._feedback_card)

        # Empty-state card (with contextual action buttons)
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

        # Session progress strip (Apple Health value-first hierarchy)
        self._session_stats_card = Card(variant=CardVariant.SUBTLE, size=CardSize.MD)
        stats_row = QHBoxLayout()
        stats_row.setSpacing(8)
        self._stat_solved = Label("0", role=TextRole.SUBHEADING, weight=700)
        self._stat_missed = Label("0", role=TextRole.SUBHEADING, weight=700)
        self._stat_left = Label("0", role=TextRole.SUBHEADING, weight=700)
        for val_lbl, cap_text in (
            (self._stat_solved, tr("play.retry.stat.solved")),
            (self._stat_missed, tr("play.retry.stat.missed")),
            (self._stat_left, tr("play.retry.stat.left")),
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
        self.btn_answer = Button(
            tr("play.retry.action.show_answer"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._show_answer,
        )
        row_top.addWidget(self.btn_hint)
        row_top.addWidget(self.btn_answer)
        al.addLayout(row_top)

        self.btn_open_analysis = Button(
            tr("play.retry.action.open_analysis"),
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            full_width=True,
            on_click=self._open_in_analysis,
        )
        al.addWidget(self.btn_open_analysis)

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
    # Loading & session lifecycle
    # ------------------------------------------------------------------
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
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.cancel()
            if worker.isRunning():
                worker.wait(3000)
            remove_worker(worker)

    def shutdown(self) -> None:
        self.stop_worker()

    def reload_corpus(
        self,
        *,
        game_id: str | None = None,
        sync: bool = False,
    ) -> None:
        """Load analyzed games off the UI thread (once), then filter in memory."""
        self.stop_worker()
        self._corpus_game_id = game_id
        usernames = self._configured_usernames()
        include_engine = (
            bool(self.config_manager.get("play_include_in_stats", False))
            if self.config_manager is not None
            else False
        )

        def _load_games() -> list[dict]:
            if self.history_manager is None:
                return []
            try:
                return self.history_manager.get_all_games()
            except Exception:
                return []

        if sync:
            report = extract_mistakes_from_games(
                _load_games(),
                usernames=usernames,
                severity="all",
                order="worst",
                include_engine_games=include_engine,
                include_both_sides=True,
                game_id=game_id,
            )
            self._on_corpus_ready(report)
            return

        self._show_loading_state()
        worker = MistakeCorpusWorker(
            _load_games,
            usernames=usernames,
            include_engine_games=include_engine,
            game_id=game_id,
            parent=self,
        )
        worker.corpus_ready.connect(self._on_corpus_ready)
        worker.done.connect(lambda w=worker: self._release_worker(w))
        self._worker = worker
        register_worker(worker)
        worker.start()

    def _release_worker(self, worker: MistakeCorpusWorker) -> None:
        remove_worker(worker)
        if self._worker is worker:
            self._worker = None

    def _show_loading_state(self) -> None:
        self._context_card.hide()
        self._feedback_card.hide()
        self._actions_wrap.hide()
        self._clear_empty_actions()
        self._empty_title.setText(tr("play.retry.loading"))
        self._empty_body.setText("")
        self._empty_card.show()

    def _batch_size(self) -> int:
        if self.config_manager is None:
            return SESSION_BATCH_SIZE
        try:
            size = int(self.config_manager.get("play_batch_size", SESSION_BATCH_SIZE) or SESSION_BATCH_SIZE)
        except (TypeError, ValueError):
            return SESSION_BATCH_SIZE
        return max(5, min(100, size))

    def _on_corpus_ready(self, report: MistakeCorpusReport) -> None:
        self._report = report
        totals: dict[str, int] = {}
        for item in report.items:
            if item.is_user_mistake:
                totals[item.game_id] = totals.get(item.game_id, 0) + 1
        if totals:
            self.progress_store.record_game_totals(totals)
        self._apply_filters()

    def _apply_filters(self) -> None:
        if self._report is None:
            return
        exclude = (
            self.progress_store.solved_keys()
            if self.chk_hide_solved.isChecked()
            else frozenset()
        )
        filtered, available = filter_and_sort_mistakes(
            self._report.items,
            severity=str(self.severity_control.value()),
            order=str(self.order_control.value()),
            include_both_sides=self.chk_both_sides.isChecked(),
            exclude_keys=exclude,
        )
        self._available_by_severity = available
        batch_size = self._batch_size()
        batch = filtered[:batch_size]
        self._remaining_pool = filtered[batch_size:]
        self._start_queue(batch)

    def _start_queue(self, items: list[MistakeItem]) -> None:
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

    def _current_item(self) -> MistakeItem | None:
        if 0 <= self._index < len(self._queue):
            return self._queue[self._index]
        return None

    def _load_current_item(self) -> None:
        item = self._current_item()
        if item is None:
            self._show_session_summary()
            return

        self._hint_stage = 0
        self._item_attempts = 0
        self._item_resolved = False
        self._item_revealed = False
        self._item_solution_uci = None
        self._reset_seq += 1
        self._feedback_card.hide()

        self._progress_badge.setText(f"{self._index + 1} / {len(self._queue)}")
        self._update_session_stats()
        self._class_badge.setText(item.classification)
        self._class_badge.set_tone(_SEVERITY_TONES.get(item.classification, "neutral"))
        if item.eval_loss_cp >= 5000:
            self._drop_badge.setText(tr("play.retry.mate_swing"))
            self._drop_badge.show()
        elif item.eval_loss_cp > 0:
            self._drop_badge.setText(f"-{item.eval_loss_cp / 100.0:.1f}")
            self._drop_badge.show()
        else:
            self._drop_badge.hide()

        self._matchup_label.setText(
            tr("play.retry.matchup", white=item.white, black=item.black)
        )
        meta_parts = [f"Move {item.move_number}"]
        if item.date:
            meta_parts.append(item.date)
        if item.opening:
            meta_parts.append(item.opening)
        self._meta_label.setText(" · ".join(meta_parts))

        board = chess.Board(item.fen_before, chess960=item.chess960)
        self.board.board = board
        self.board.is_chess960 = item.chess960
        self.board.is_flipped = item.player_color is chess.BLACK
        self.board.selected_square = None
        self.board.legal_destinations = []
        self.board.set_premove_squares(None)
        if item.prev_move_uci:
            try:
                self.board.last_move = chess.Move.from_uci(item.prev_move_uci)
            except ValueError:
                self.board.last_move = None
        else:
            self.board.last_move = None
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()

        self.btn_hint.setEnabled(True)
        self.btn_answer.setEnabled(True)
        self.btn_next.setText(tr("play.retry.action.skip"))
        self.btn_next.set_variant(ButtonVariant.HOLLOW)

    # ------------------------------------------------------------------
    # Interaction & grading
    # ------------------------------------------------------------------
    def _reset_board_to_item(self, item: MistakeItem) -> None:
        self.board.board = chess.Board(item.fen_before, chess960=item.chess960)
        self.board.selected_square = None
        self.board.legal_destinations = []
        self.board.set_interactive(True)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()

    def _on_user_move_made(self, _fen: str) -> None:
        item = self._current_item()
        if item is None or self._item_resolved or not self.board.board.move_stack:
            return
        move = self.board.board.move_stack[-1]
        self._item_attempts += 1
        verdict = grade_mistake_attempt(item, move)

        if verdict == "solved":
            first_try = self._item_attempts == 1 and not self._item_revealed
            self._item_resolved = True
            self._item_solution_uci = move.uci()
            self.board.set_premove_squares(None)
            self.board.set_interactive(False)
            self._session_attempted += 1
            self._session_solved += 1
            if first_try:
                self._session_first_try += 1
            self.progress_store.record_mistake_result(
                item.item_key, solved=True, first_try=first_try
            )
            self.progress_changed.emit()

            detail = self._format_solution_detail(item)
            self._show_feedback(tr("play.retry.feedback.solved"), detail)
            self._mark_item_finished()
            return

        if verdict == "repeated":
            self._show_feedback(
                tr("play.retry.feedback.repeated"),
                tr("play.retry.feedback.repeated_detail", move=item.played_san),
            )
        else:
            self._show_feedback(
                tr("play.retry.feedback.incorrect"),
                tr("play.retry.feedback.try_again"),
            )
        self._flash_wrong_move_and_reset(item, move)

    def _flash_wrong_move_and_reset(
        self, item: MistakeItem, move: chess.Move
    ) -> None:
        """Briefly highlight the wrong move in red, play audio feedback, then reset."""
        self._reset_seq += 1
        seq = self._reset_seq
        self.board.sound_event.emit(ILLEGAL_SOUND)
        self.board.set_interactive(False)
        self.board.set_premove_squares((move.from_square, move.to_square))

        def _restore() -> None:
            if seq != self._reset_seq or self._item_resolved:
                return
            self.board.set_premove_squares(None)
            self._reset_board_to_item(item)

        QTimer.singleShot(_WRONG_FLASH_MS, _restore)

    def _show_hint(self) -> None:
        item = self._current_item()
        if item is None or self._item_resolved:
            return
        best = chess.Move.from_uci(item.best_uci)
        self._hint_stage = min(2, self._hint_stage + 1)
        if self._hint_stage == 1:
            self.board.set_premove_squares((best.from_square, best.from_square))
            self._show_feedback(
                tr("play.retry.feedback.hint_piece"),
                tr("play.retry.feedback.hint_again"),
            )
        else:
            self.board.set_premove_squares((best.from_square, best.to_square))
            self._show_feedback(
                tr("play.retry.feedback.hint_move"),
                tr("play.retry.feedback.best_move", move=item.best_san),
            )

    def _show_answer(self) -> None:
        item = self._current_item()
        if item is None or self._item_resolved:
            return
        self._reset_seq += 1
        self._item_resolved = True
        self._item_revealed = True
        self._item_solution_uci = item.best_uci
        self._session_attempted += 1
        self._session_missed.append(item)
        self.progress_store.record_mistake_result(
            item.item_key, solved=False, first_try=False, revealed=True
        )
        self.progress_changed.emit()

        board = chess.Board(item.fen_before, chess960=item.chess960)
        best = chess.Move.from_uci(item.best_uci)
        board.push(best)
        self.board.board = board
        self.board.last_move = best
        self.board.set_premove_squares(None)
        self.board.set_interactive(False)
        self.board.draw_interactive_overlays()
        self.board.svg_widget.update()

        detail = self._format_solution_detail(item)
        self._show_feedback(tr("play.retry.feedback.revealed"), detail)
        self._mark_item_finished()

    def _format_solution_detail(self, item: MistakeItem) -> str:
        lines = [tr("play.retry.feedback.best_move", move=item.best_san)]
        if item.pv:
            try:
                replay = chess.Board(item.fen_before, chess960=item.chess960)
                san_line: list[str] = []
                for uci in item.pv[:6]:
                    mv = chess.Move.from_uci(uci)
                    if mv not in replay.legal_moves:
                        break
                    san_line.append(replay.san(mv))
                    replay.push(mv)
                if san_line:
                    lines.append(
                        tr("play.retry.feedback.line", line=" ".join(san_line))
                    )
            except ValueError:
                pass
        if item.explanation:
            lines.append(
                tr(
                    "play.retry.feedback.played_note",
                    move=item.played_san,
                    note=item.explanation,
                )
            )
        return "\n".join(lines)

    def _update_session_stats(self) -> None:
        left = max(0, len(self._queue) - self._index - (1 if self._item_resolved else 0))
        self._stat_solved.setText(str(self._session_solved))
        self._stat_missed.setText(str(len(self._session_missed)))
        self._stat_left.setText(str(left + len(self._remaining_pool)))

    def _mark_item_finished(self) -> None:
        self._update_session_stats()
        self.btn_hint.setEnabled(False)
        self.btn_answer.setEnabled(False)
        is_last = self._index >= len(self._queue) - 1
        self.btn_next.setText(
            tr("play.retry.action.finish") if is_last else tr("play.retry.action.next")
        )
        self.btn_next.set_variant(ButtonVariant.PRIMARY)

    def _show_feedback(self, title: str, detail: str) -> None:
        self._feedback_title.setText(title)
        self._feedback_detail.setText(detail)
        self._feedback_card.show()

    def _advance(self) -> None:
        if self._index < len(self._queue) - 1:
            self._index += 1
            self._load_current_item()
        else:
            self._show_session_summary()

    def _open_in_analysis(self) -> None:
        item = self._current_item()
        if item is not None:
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
        self.board.set_premove_squares(None)
        self.board.set_interactive(False)
        self.board.svg_widget.update()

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
        elif not report.has_usernames and not self.chk_both_sides.isChecked():
            self._empty_title.setText(tr("play.retry.empty.no_username.title"))
            self._empty_body.setText(tr("play.retry.empty.no_username.body"))
            self._empty_actions.addWidget(
                Button(
                    tr("play.retry.action.drill_both_sides"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=lambda: self.chk_both_sides.setChecked(True),
                )
            )
        elif sum(self._available_by_severity.values()) > 0:
            self._empty_title.setText(tr("play.retry.empty.filter_narrow.title"))
            self._empty_body.setText(tr("play.retry.empty.filter_narrow.body"))
            self._empty_actions.addWidget(
                Button(
                    tr("play.retry.action.show_all"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=lambda: self.severity_control.set_value("all"),
                )
            )
        elif self.chk_hide_solved.isChecked() and self._report.items:
            self._empty_title.setText(tr("play.retry.empty.all_solved.title"))
            self._empty_body.setText(tr("play.retry.empty.all_solved.body"))
            self._empty_actions.addWidget(
                Button(
                    tr("play.retry.action.show_solved"),
                    variant=ButtonVariant.PRIMARY,
                    size=ButtonSize.SM,
                    full_width=True,
                    on_click=lambda: self.chk_hide_solved.setChecked(False),
                )
            )
        else:
            self._empty_title.setText(tr("play.retry.empty.none.title"))
            self._empty_body.setText(tr("play.retry.empty.none.body"))
        self._empty_card.show()

    def _show_session_summary(self) -> None:
        acc = (
            f"{(self._session_first_try / self._session_attempted) * 100.0:.0f}%"
            if self._session_attempted > 0
            else "—"
        )
        desc = tr(
            "play.retry.summary.body",
            solved=self._session_solved,
            total=len(self._queue),
            accuracy=acc,
        )
        manager = OverlayManager.for_window(self)
        card = manager.create_card(
            title=tr("play.retry.summary.title"),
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
                on_click=lambda: _close_and(lambda: self._start_queue(list(self._queue))),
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
