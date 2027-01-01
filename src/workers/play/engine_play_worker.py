# SPDX-License-Identifier: GPL-3.0-only
"""Dedicated engine-reply worker for Play vs Engine matches."""

from __future__ import annotations

import queue
import threading
from dataclasses import dataclass

import chess
import chess.engine
from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.engine.process import (
    force_stop_engine_process,
    hidden_console_kwargs,
)
from src.backend.play.models import StrengthProfile
from src.backend.play.strength import uci_options_for
from src.constants import DEFAULT_ENGINE_HASH_MB
from src.utils.logger import logger


@dataclass(frozen=True)
class _PlayRequest:
    request_id: int
    fen: str
    chess960: bool
    strength: StrengthProfile
    starting_fen: str = ""
    moves_uci: tuple[str, ...] = ()


@dataclass(frozen=True)
class EnginePlayReply:
    """Best-move reply paired with a White-perspective evaluation."""

    request_id: int
    uci: str
    score_cp: int | None = None
    score_mate: int | None = None


def _extract_white_pov_score(
    info: dict | None,
) -> tuple[int | None, int | None]:
    """Convert python-chess score info into White-perspective ``(cp, mate)``."""
    if not info:
        return None, None
    raw_score = info.get("score")
    if raw_score is None:
        return None, None
    white_score = raw_score.white()
    if white_score.is_mate():
        return None, white_score.mate()
    return white_score.score(), None


class EnginePlayWorker(QThread):
    """Run calibrated single-move ``engine.play()`` searches off the UI thread.

    Every request carries a monotonically increasing ``request_id``. Late or
    superseded replies are silently dropped so takebacks, resignations, or
    resets never receive stale moves.
    """

    reply_ready = pyqtSignal(object)  # emits EnginePlayReply
    failed = pyqtSignal(str)

    def __init__(self, engine_path: str, parent=None):
        super().__init__(parent)
        self._engine_path = engine_path
        self._queue: queue.Queue[_PlayRequest | None] = queue.Queue()
        self._lock = threading.Lock()
        self._active_request_id = 0
        self._running = False
        self._engine: chess.engine.SimpleEngine | None = None
        self._engine_path_used: str | None = None
        self._chess960_used: bool | None = None
        self._applied_strength_opts: tuple[tuple[str, int | bool], ...] | None = None

    def next_request_id(self) -> int:
        with self._lock:
            self._active_request_id += 1
            return self._active_request_id

    def request_move(
        self,
        *,
        fen: str,
        chess960: bool,
        strength: StrengthProfile,
        starting_fen: str = "",
        moves_uci: tuple[str, ...] = (),
        request_id: int | None = None,
    ) -> int:
        """Queue a new reply search and supersede any older pending request."""
        with self._lock:
            if request_id is None:
                self._active_request_id += 1
                rid = self._active_request_id
            else:
                self._active_request_id = request_id
                rid = request_id
        self._drain_queue()
        self._queue.put(
            _PlayRequest(
                request_id=rid,
                fen=fen,
                chess960=chess960,
                strength=strength,
                starting_fen=starting_fen,
                moves_uci=moves_uci,
            )
        )
        if not self.isRunning():
            self.start()
        return rid

    def cancel(self) -> None:
        """Invalidate any in-flight or queued search without killing the thread."""
        with self._lock:
            self._active_request_id += 1
        self._drain_queue()

    def set_engine_path(self, path: str) -> None:
        if path == self._engine_path:
            return
        self._engine_path = path
        self.cancel()

    def stop(self, *, wait: bool = True) -> None:
        """Cooperatively stop the worker; never calls ``QThread.terminate()``."""
        self._running = False
        self.cancel()
        self._queue.put(None)
        if wait and self.isRunning() and not self.wait(3000):
            logger.warning(
                "Engine play worker did not stop in time; stopping engine process."
            )
            force_stop_engine_process(self._engine)
            if not self.wait(2000):
                logger.warning("Engine play worker is still exiting after engine stop.")

    def _is_current(self, request_id: int) -> bool:
        with self._lock:
            return self._running and request_id == self._active_request_id

    def _drain_queue(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break

    def _ensure_engine(self, *, chess960: bool) -> chess.engine.SimpleEngine:
        if (
            self._engine is not None
            and self._engine_path_used == self._engine_path
            and self._chess960_used == chess960
        ):
            return self._engine

        self._dispose_engine()
        logger.info("Starting Play engine: %s (chess960=%s)", self._engine_path, chess960)
        engine = chess.engine.SimpleEngine.popen_uci(
            self._engine_path, **hidden_console_kwargs()
        )
        base_opts: dict[str, int | bool] = {
            "Threads": 1,
            "Hash": DEFAULT_ENGINE_HASH_MB,
        }
        if chess960 and "UCI_Chess960" in engine.options:
            base_opts["UCI_Chess960"] = True
        engine.configure(base_opts)
        self._engine = engine
        self._engine_path_used = self._engine_path
        self._chess960_used = chess960
        return engine

    def _dispose_engine(self) -> None:
        engine, self._engine = self._engine, None
        self._engine_path_used = None
        self._chess960_used = None
        self._applied_strength_opts = None
        if engine is not None:
            try:
                engine.quit()
            except Exception as exc:
                logger.debug("Failed to quit Play engine cleanly: %s", exc)
                force_stop_engine_process(engine)

    def _evaluate_request(self, request: _PlayRequest) -> EnginePlayReply | None:
        if not self._is_current(request.request_id):
            return None
        if request.starting_fen and request.moves_uci:
            board = chess.Board(request.starting_fen, chess960=request.chess960)
            for uci in request.moves_uci:
                board.push_uci(uci)
        else:
            board = chess.Board(request.fen, chess960=request.chess960)
        if board.is_game_over():
            return None

        engine = self._ensure_engine(chess960=request.chess960)
        strength_opts, depth_cap = uci_options_for(request.strength, engine.options)
        opts_key = tuple(sorted(strength_opts.items()))
        if strength_opts and opts_key != self._applied_strength_opts:
            engine.configure(strength_opts)
            self._applied_strength_opts = opts_key

        limit = (
            chess.engine.Limit(
                depth=depth_cap,
                time=max(0.1, float(request.strength.move_time_s)),
            )
            if depth_cap is not None
            else chess.engine.Limit(time=max(0.1, float(request.strength.move_time_s)))
        )

        # Single search returns both best move and score (no duplicate analysis pass).
        play_result = engine.play(board, limit, info=chess.engine.INFO_SCORE)
        if not self._is_current(request.request_id) or play_result.move is None:
            return None

        cp, mate = _extract_white_pov_score(play_result.info)
        return EnginePlayReply(
            request_id=request.request_id,
            uci=play_result.move.uci(),
            score_cp=cp,
            score_mate=mate,
        )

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
                if not self._is_current(request.request_id):
                    continue
                try:
                    reply = self._evaluate_request(request)
                except Exception as exc:
                    if self._is_current(request.request_id):
                        logger.error("Play engine search failed: %s", exc)
                        self.failed.emit(str(exc))
                    self._dispose_engine()
                    continue
                if reply is not None and self._is_current(request.request_id):
                    self.reply_ready.emit(reply)
        finally:
            self._running = False
            self._dispose_engine()
            logger.info("EnginePlayWorker stopped")


__all__ = ["EnginePlayReply", "EnginePlayWorker"]
