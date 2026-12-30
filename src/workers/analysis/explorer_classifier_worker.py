# SPDX-License-Identifier: GPL-3.0-only
"""One-shot Stockfish evaluations for Explorer move classification.

The Explorer classifies moves independently of live engine lines.  This
worker owns a small, single-threaded engine process and evaluates explicit
FEN jobs against the same depth, time and Multi-PV settings as full-game
analysis.  Results include both White-perspective scores (for win
probabilities) and side-to-move Multi-PV entries (the convention expected by
``classify_move``).
"""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass
from typing import Any

import chess
import chess.engine
from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.analysis.engine_line import MATE_SCORE_CP
from src.backend.engine.process import (
    force_stop_engine_process,
    hidden_console_kwargs,
)
from src.backend.storage.cache import AnalysisCache
from src.constants import DEFAULT_ENGINE_HASH_MB
from src.utils.logger import logger

_CLASSIFIER_THREADS = 1


@dataclass(frozen=True)
class EvaluationRequest:
    """One explicit position evaluation request."""

    request_id: int
    fen: str
    depth: int
    time_limit: float | None
    multi_pv: int
    chess960: bool = False
    use_cache: bool = True


@dataclass(frozen=True)
class PositionEvaluation:
    """Evaluation result used by the Explorer classifier."""

    request_id: int
    fen: str
    depth: int | None
    cp: int | None
    mate: int | None
    best_move: str | None
    multi_pvs: tuple[dict[str, int | None], ...] = ()


def _relative_scores(score) -> tuple[int | None, int | None]:
    """Return side-to-move cp/mate in the Analyzer's cache convention."""
    relative = score.relative
    mate = relative.mate()
    cp = relative.score(mate_score=100000)
    return cp, mate


def _white_scores(score) -> tuple[int | None, int | None]:
    """Return White-perspective cp/mate for win-probability math."""
    white = score.white()
    mate = white.mate()
    cp = None if mate is not None else white.score(mate_score=MATE_SCORE_CP)
    return cp, mate


def _pv_uci(info: dict) -> tuple[str, ...]:
    moves = info.get("pv") or ()
    result = []
    for move in moves:
        if isinstance(move, str):
            result.append(move)
        else:
            result.append(move.uci())
    return tuple(result)


def _evaluation_from_infos(
    request: EvaluationRequest,
    info_list: list[dict],
    *,
    cached: bool,
) -> PositionEvaluation | None:
    """Build one evaluation from engine info dicts or cache records."""
    ranked: list[tuple[int, dict]] = []
    for index, info in enumerate(info_list):
        if not isinstance(info, dict):
            continue
        rank = info.get("multipv", index + 1)
        ranked.append((int(rank) if isinstance(rank, int) else index + 1, info))
    if not ranked:
        return None
    ranked.sort(key=lambda item: item[0])

    multi_pvs: list[dict[str, int | None]] = []
    best_cp = None
    best_mate = None
    best_move = None
    best_depth = None

    for position, (rank, info) in enumerate(ranked):
        pv = _pv_uci(info)
        if rank == 1 or position == 0:
            best_move = pv[0] if pv else None
            depth = info.get("depth")
            best_depth = int(depth) if isinstance(depth, int) else None

        if cached:
            rel_cp = info.get("cp")
            rel_mate = info.get("mate")
        else:
            score = info.get("score")
            if score is None:
                continue
            rel_cp, rel_mate = _relative_scores(score)

        if rel_cp is None and rel_mate is None:
            continue

        multi_pvs.append({"cp": rel_cp, "mate": rel_mate})

        if rank == 1 or position == 0:
            if cached:
                white_cp = rel_cp
                white_mate = rel_mate
                if request_fen_board(request).turn == chess.BLACK:
                    white_cp = -white_cp if white_cp is not None else None
                    white_mate = -white_mate if white_mate is not None else None
                best_cp = white_cp
                best_mate = white_mate
            else:
                best_cp, best_mate = _white_scores(info["score"])

    if not multi_pvs:
        return None

    return PositionEvaluation(
        request_id=request.request_id,
        fen=request.fen,
        depth=best_depth,
        cp=best_cp,
        mate=best_mate,
        best_move=best_move,
        multi_pvs=tuple(multi_pvs),
    )


def request_fen_board(request: EvaluationRequest) -> chess.Board:
    """Board for a request; kept separate so cached score signs are explicit."""
    return chess.Board(request.fen, chess960=request.chess960)


def _terminal_evaluation(request: EvaluationRequest) -> PositionEvaluation | None:
    """Represent finished positions without asking the engine for a score."""
    board = request_fen_board(request)
    if board.is_checkmate():
        # The side to move is mated.  White-perspective mate is +1 when Black
        # is mated and -1 when White is mated.
        mate = 1 if board.turn == chess.BLACK else -1
        return PositionEvaluation(
            request_id=request.request_id,
            fen=request.fen,
            depth=None,
            cp=None,
            mate=mate,
            best_move=None,
        )
    if board.is_game_over():
        return PositionEvaluation(
            request_id=request.request_id,
            fen=request.fen,
            depth=None,
            cp=0,
            mate=None,
            best_move=None,
        )
    return None


def _serialize_infos(info_list: list[dict], requested_depth: int) -> list[dict]:
    """Serialize engine info for ``AnalysisCache`` (Analyzer-compatible)."""
    serialized = []
    for info in info_list:
        if not isinstance(info, dict):
            continue
        item: dict[str, Any] = {}
        score = info.get("score")
        if score is not None:
            if score.is_mate():
                item["mate"] = score.relative.mate()
            else:
                item["cp"] = score.relative.score(mate_score=10000)
        item["pv"] = [move.uci() for move in info.get("pv", [])]
        item["depth"] = info.get("depth", requested_depth)
        serialized.append(item)
    return serialized


class ExplorerClassifierWorker(QThread):
    """Evaluate classification positions one at a time on a private engine."""

    evaluated = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, engine_path: str, parent=None):
        super().__init__(parent)
        self._engine_path = engine_path
        self._queue: queue.Queue[EvaluationRequest | None] = queue.Queue()
        self._cancel_event = threading.Event()
        self._running = False
        self._engine: chess.engine.SimpleEngine | None = None
        self._engine_path_used: str | None = None
        self._cache: AnalysisCache | None = None
        self._cache_disabled = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def request(self, request: EvaluationRequest) -> None:
        self._cancel_event.clear()
        self._queue.put(request)
        if not self.isRunning():
            self.start()

    def cancel(self) -> None:
        self._cancel_event.set()
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def set_engine_path(self, path: str) -> None:
        if path == self._engine_path:
            return
        self._engine_path = path
        self.cancel()

    def stop(self, *, wait: bool = True) -> None:
        self._running = False
        self._cancel_event.set()
        self._queue.put(None)
        if wait and self.isRunning() and not self.wait(3000):
            logger.warning(
                "Explorer classifier worker did not stop in time; stopping engine process."
            )
            force_stop_engine_process(self._engine)
            if not self.wait(2000):
                logger.warning(
                    "Explorer classifier worker is still exiting after engine stop."
                )

    # ------------------------------------------------------------------
    # Worker loop
    # ------------------------------------------------------------------
    def run(self) -> None:
        self._running = True
        try:
            while self._running:
                try:
                    request = self._queue.get(timeout=0.1)
                except queue.Empty:
                    continue
                if request is None:
                    break
                if self._cancel_event.is_set():
                    continue
                try:
                    evaluation = self._evaluate(request)
                except Exception as exc:
                    logger.error("Explorer classifier evaluation failed: %s", exc)
                    self.failed.emit(str(exc))
                    continue
                if evaluation is not None and not self._cancel_event.is_set():
                    self.evaluated.emit(evaluation)
        finally:
            self._dispose_engine()
            logger.info("Explorer classifier worker stopped")

    def _evaluate(self, request: EvaluationRequest) -> PositionEvaluation | None:
        terminal = _terminal_evaluation(request)
        if terminal is not None:
            return terminal

        cache = self._analysis_cache() if request.use_cache else None
        if cache is not None:
            cached = cache.get_analysis(
                request.fen,
                {"depth": request.depth, "multi_pv": request.multi_pv},
            )
            if cached:
                if isinstance(cached, dict):
                    cached = [cached]
                if isinstance(cached, list):
                    evaluation = _evaluation_from_infos(
                        request, cached, cached=True
                    )
                    if evaluation is not None:
                        return evaluation

        engine = self._ensure_engine()
        infos: dict[int, dict] = {}
        limit = chess.engine.Limit(
            time=request.time_limit,
            depth=request.depth,
        )
        with engine.analysis(
            request_fen_board(request),
            limit,
            multipv=max(1, request.multi_pv),
        ) as analysis:
            for info in analysis:
                if self._cancel_event.is_set() or not self._running:
                    analysis.stop()
                    return None
                rank = info.get("multipv", 1)
                infos[int(rank) if isinstance(rank, int) else 1] = info

        info_list = [infos[rank] for rank in sorted(infos)]
        if not info_list:
            return None
        evaluation = _evaluation_from_infos(request, info_list, cached=False)
        if evaluation is not None and cache is not None:
            cache.save_analysis(
                request.fen,
                {"depth": request.depth, "multi_pv": request.multi_pv},
                _serialize_infos(info_list, request.depth),
            )
        return evaluation

    # ------------------------------------------------------------------
    # Engine / cache lifecycle
    # ------------------------------------------------------------------
    def _analysis_cache(self) -> AnalysisCache | None:
        if self._cache_disabled:
            return None
        if self._cache is None:
            try:
                self._cache = AnalysisCache()
            except Exception as exc:
                logger.warning("Explorer classifier cache unavailable: %s", exc)
                self._cache_disabled = True
                return None
        return self._cache

    def _ensure_engine(self) -> chess.engine.SimpleEngine:
        if (
            self._engine is not None
            and self._engine_path_used == self._engine_path
        ):
            return self._engine

        self._dispose_engine()
        logger.info(
            "Starting Explorer classifier engine: %s", self._engine_path
        )
        self._engine = chess.engine.SimpleEngine.popen_uci(
            self._engine_path, **hidden_console_kwargs()
        )
        self._engine.configure(
            {"Threads": _CLASSIFIER_THREADS, "Hash": DEFAULT_ENGINE_HASH_MB}
        )
        self._engine_path_used = self._engine_path
        return self._engine

    def _dispose_engine(self) -> None:
        engine, self._engine = self._engine, None
        self._engine_path_used = None
        if engine is not None:
            try:
                engine.quit()
            except Exception as exc:
                logger.debug("Failed to stop Explorer classifier engine: %s", exc)
                force_stop_engine_process(engine)
