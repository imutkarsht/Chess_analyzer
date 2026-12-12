# SPDX-License-Identifier: GPL-3.0-only
"""Background move classification for the Opening Explorer.

Classification is deliberately independent from board navigation and live
engine lines.  Jobs move through a small queue, evaluations are cached by
position, and every result is checked against the generation and move it was
created for before it reaches the move list.
"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from types import SimpleNamespace

import chess
from PyQt6.QtCore import QObject, pyqtSignal

from src.backend.analysis.chess_utils import position_key
from src.backend.analysis.math_utils import get_win_probability
from src.backend.analysis.move_classifier import classify_move
from src.gui.views.explorer.types import ClassificationContext
from src.utils.logger import logger
from src.workers.analysis.explorer_classifier_worker import (
    EvaluationRequest,
    ExplorerClassifierWorker,
    PositionEvaluation,
)

_MISSING_LABELS = {None, "", "Pending"}
_EVAL_CACHE_LIMIT = 512


@dataclass(frozen=True)
class _ClassificationJob:
    generation: int
    index: int
    uci: str
    san: str
    fen_before: str
    fen_after: str
    prev_uci: str | None
    chess960: bool


class ExplorerClassifier(QObject):
    """Classify Explorer moves without moving the board or blocking the UI."""

    classified = pyqtSignal(int, str)
    pending_changed = pyqtSignal(int, bool)
    error = pyqtSignal(str)

    def __init__(
        self,
        engine_path: str,
        config_manager,
        *,
        book_check: Callable[[str, str, bool], bool] | None = None,
        evaluator=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._config = config_manager
        self._book_check = book_check or (lambda _fen, _uci, _safe: False)
        self._evaluator = evaluator or ExplorerClassifierWorker(
            engine_path, parent=self
        )
        self._evaluator.evaluated.connect(self._on_evaluated)
        self._evaluator.failed.connect(self._on_failed)
        self._engine_path = engine_path

        self._queue: deque[_ClassificationJob] = deque()
        self._queued_indices: set[int] = set()
        self._generation = 0
        self._pending_index: int | None = None
        self._active_job: _ClassificationJob | None = None
        self._awaiting_id: int | None = None
        self._awaiting_fen: str | None = None
        self._request_seq = 0
        self._enabled = False
        self._paused = False
        self._cache: OrderedDict[str, PositionEvaluation] = OrderedDict()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if enabled == self._enabled:
            if enabled:
                self._advance()
            return
        self._enabled = enabled
        if not enabled:
            self._cancel_all()
            return
        self._advance()

    def reset(self) -> None:
        """Invalidate all queued and in-flight work for the current history."""
        self._generation += 1
        self._cancel_all()

    def enqueue_all(
        self,
        move_history: list[tuple],
        classifications: list[str | None],
        chess960: bool,
    ) -> None:
        """Replace the queue with every unclassified move in the history."""
        self.reset()
        for index, record in enumerate(move_history):
            label = classifications[index] if index < len(classifications) else None
            if not self._is_missing(label):
                continue
            self._enqueue(
                self._job_from_history(
                    index, record, move_history, chess960, self._generation
                )
            )
        self._advance()

    def enqueue_move(
        self,
        index: int,
        move,
        fen_before: str,
        fen_after: str,
        san: str,
        *,
        prev_uci: str | None,
        chess960: bool,
        classification: str | None = None,
    ) -> None:
        """Prioritize a newly played move while keeping the backlog intact."""
        if not self._is_missing(classification):
            return
        job = _ClassificationJob(
            generation=self._generation,
            index=index,
            uci=move.uci(),
            san=san,
            fen_before=fen_before,
            fen_after=fen_after,
            prev_uci=prev_uci,
            chess960=chess960,
        )
        if index in self._queued_indices:
            return
        # Never displace the job whose evaluation is already in flight.
        if self._awaiting_id is not None and self._queue:
            self._queue.insert(1, job)
        else:
            self._queue.appendleft(job)
        self._queued_indices.add(index)
        self._advance()

    def truncate(self, last_index: int) -> None:
        """Drop jobs for moves that no longer exist after a history rewrite."""
        if self._active_job is not None and self._active_job.index > last_index:
            self._cancel_active()
            self._clear_pending()
        self._queue = deque(
            job for job in self._queue if job.index <= last_index
        )
        self._queued_indices = {job.index for job in self._queue}
        self._advance()

    def set_engine_path(self, path: str) -> None:
        if path == self._engine_path:
            return
        self._engine_path = path
        setter = getattr(self._evaluator, "set_engine_path", None)
        if setter is not None:
            setter(path)
        self._cancel_active()
        self._clear_pending()
        self._cache.clear()
        self._advance()

    def pause(self) -> None:
        if self._paused:
            return
        self._paused = True
        self._cancel_active()
        self._clear_pending()

    def resume(self) -> None:
        if not self._paused:
            self._advance()
            return
        self._paused = False
        self._advance()

    def shutdown(self) -> None:
        self._enabled = False
        self._cancel_all()
        self._cache.clear()
        stopper = getattr(self._evaluator, "stop", None)
        if stopper is not None:
            stopper(wait=True)

    # ------------------------------------------------------------------
    # Queue driver
    # ------------------------------------------------------------------
    def _advance(self) -> None:
        if (
            not self._enabled
            or self._paused
            or self._awaiting_id is not None
        ):
            return

        while self._queue:
            job = self._queue[0]
            if job.generation != self._generation:
                self._drop_head()
                continue

            if self._is_book_move(job):
                self._complete(job, "Book")
                continue
            if job.san.endswith("#"):
                self._complete(job, "Best")
                continue

            before = self._cached_eval(job.fen_before)
            if before is None:
                self._start_eval(job, job.fen_before)
                return
            after = self._cached_eval(job.fen_after)
            if after is None:
                self._start_eval(job, job.fen_after)
                return

            classification = self._classify(job, before, after)
            if classification:
                self._complete(job, classification)
            else:
                logger.warning(
                    "Explorer classification produced no label for move %s",
                    job.uci,
                )
                self._drop_head()

    def _start_eval(self, job: _ClassificationJob, fen: str) -> None:
        depth, time_limit, multi_pv, use_cache = self._evaluation_settings()
        self._active_job = job
        self._mark_pending(job.index)
        self._request_seq += 1
        self._awaiting_id = self._request_seq
        self._awaiting_fen = fen
        request = EvaluationRequest(
            request_id=self._awaiting_id,
            fen=fen,
            depth=depth,
            time_limit=time_limit,
            multi_pv=multi_pv,
            chess960=job.chess960,
            use_cache=use_cache,
        )
        try:
            self._evaluator.request(request)
        except Exception as exc:
            self._fail(f"Could not start classification engine: {exc}")

    def _complete(self, job: _ClassificationJob, label: str) -> None:
        self._clear_pending()
        self._drop_head()
        self.classified.emit(job.index, label)

    def _drop_head(self) -> None:
        if not self._queue:
            return
        job = self._queue.popleft()
        self._queued_indices.discard(job.index)
        if self._active_job is job:
            self._active_job = None
        if self._pending_index == job.index:
            self._clear_pending()

    # ------------------------------------------------------------------
    # Evaluations
    # ------------------------------------------------------------------
    def _on_evaluated(self, evaluation: PositionEvaluation) -> None:
        if self._awaiting_id is None or evaluation.request_id != self._awaiting_id:
            return
        if (
            self._awaiting_fen is not None
            and position_key(evaluation.fen) != position_key(self._awaiting_fen)
        ):
            return

        self._awaiting_id = None
        self._awaiting_fen = None
        job = self._active_job
        if job is None or job.generation != self._generation:
            self._active_job = None
            self._clear_pending()
            self._advance()
            return

        if evaluation.cp is None and evaluation.mate is None:
            logger.warning(
                "Explorer classifier returned no score for %s", evaluation.fen
            )
            self._drop_head()
            self._advance()
            return

        self._cache_eval(evaluation)
        self._advance()

    def _on_failed(self, message: str) -> None:
        if self._awaiting_id is None:
            return
        self._fail(f"Explorer classification failed: {message}")

    def _fail(self, message: str) -> None:
        logger.warning(message)
        self._cancel_active()
        self._clear_pending()
        self._queue.clear()
        self._queued_indices.clear()
        self.error.emit(message)

    def _cached_eval(self, fen: str) -> PositionEvaluation | None:
        key = position_key(fen)
        evaluation = self._cache.get(key)
        if evaluation is None:
            return None
        if evaluation.depth is None:
            # Terminal positions (checkmate/stalemate) have no search depth
            # and no Multi-PV list, but their score is final.
            self._cache.move_to_end(key)
            return evaluation
        depth, _time_limit, multi_pv, _use_cache = self._evaluation_settings()
        if evaluation.depth < depth:
            self._cache.pop(key, None)
            return None
        if len(evaluation.multi_pvs) < multi_pv:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return evaluation

    def _cache_eval(self, evaluation: PositionEvaluation) -> None:
        key = position_key(evaluation.fen)
        self._cache[key] = evaluation
        self._cache.move_to_end(key)
        while len(self._cache) > _EVAL_CACHE_LIMIT:
            self._cache.popitem(last=False)

    # ------------------------------------------------------------------
    # Classification
    # ------------------------------------------------------------------
    def _classify(
        self,
        job: _ClassificationJob,
        before: PositionEvaluation,
        after: PositionEvaluation,
    ) -> str | None:
        try:
            board = chess.Board(job.fen_before, chess960=job.chess960)
        except ValueError:
            return None

        side = "white" if board.turn == chess.WHITE else "black"
        context = ClassificationContext(
            san=job.san,
            uci=job.uci,
            best_move=before.best_move,
            eval_before_cp=before.cp,
            eval_before_mate=before.mate,
            eval_after_cp=after.cp,
            eval_after_mate=after.mate,
            fen_before=job.fen_before,
            win_chance_before=get_win_probability(before.cp, before.mate),
            win_chance_after=get_win_probability(after.cp, after.mate),
        )
        wpl = (
            context.win_chance_before - context.win_chance_after
            if side == "white"
            else context.win_chance_after - context.win_chance_before
        )
        wpl = max(0.0, wpl)
        prev_move = (
            SimpleNamespace(uci=job.prev_uci) if job.prev_uci else None
        )
        classify_move(
            context,
            wpl,
            side,
            list(before.multi_pvs),
            prev_move=prev_move,
        )
        return context.classification

    def _is_book_move(self, job: _ClassificationJob) -> bool:
        try:
            return bool(
                self._book_check(job.fen_before, job.uci, job.chess960)
            )
        except Exception as exc:
            logger.warning(
                "Explorer book check failed for %s: %s", job.uci, exc
            )
            return False

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _is_missing(label: str | None) -> bool:
        return label in _MISSING_LABELS

    @staticmethod
    def _job_from_history(
        index: int,
        record: tuple,
        move_history: list[tuple],
        chess960: bool,
        generation: int,
    ) -> _ClassificationJob:
        move, fen_before, fen_after, san = record
        prev_uci = (
            move_history[index - 1][0].uci() if index > 0 else None
        )
        return _ClassificationJob(
            generation=generation,
            index=index,
            uci=move.uci(),
            san=san,
            fen_before=fen_before,
            fen_after=fen_after,
            prev_uci=prev_uci,
            chess960=chess960,
        )

    def _enqueue(self, job: _ClassificationJob) -> None:
        if job.index in self._queued_indices:
            return
        if job.generation != self._generation:
            return
        self._queue.append(job)
        self._queued_indices.add(job.index)

    def _mark_pending(self, index: int) -> None:
        if self._pending_index == index:
            return
        self._clear_pending()
        self._pending_index = index
        self.pending_changed.emit(index, True)

    def _clear_pending(self) -> None:
        if self._pending_index is None:
            return
        index, self._pending_index = self._pending_index, None
        self.pending_changed.emit(index, False)

    def _cancel_active(self) -> None:
        if self._awaiting_id is not None:
            canceller = getattr(self._evaluator, "cancel", None)
            if canceller is not None:
                canceller()
        self._awaiting_id = None
        self._awaiting_fen = None
        self._active_job = None

    def _cancel_all(self) -> None:
        self._cancel_active()
        self._clear_pending()
        self._queue.clear()
        self._queued_indices.clear()

    def _evaluation_settings(self) -> tuple[int, float | None, int, bool]:
        try:
            depth = max(1, int(self._config.analysis_depth))
        except Exception:
            depth = 16
        try:
            time_limit = self._config.time_per_move
            time_limit = (
                float(time_limit) if time_limit is not None else None
            )
        except Exception:
            time_limit = 1.0
        try:
            multi_pv = max(1, int(self._config.multi_pv))
        except Exception:
            multi_pv = 2
        try:
            use_cache = bool(self._config.use_cache)
        except Exception:
            use_cache = True
        return depth, time_limit, multi_pv, use_cache
