# SPDX-License-Identifier: GPL-3.0-only
"""Monotonic drift-free chess clock controller for Play vs Engine."""

from __future__ import annotations

import time
from collections.abc import Callable

import chess
from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from src.backend.play.models import ClockConfig

_LOW_TIME_MS = 20_000
_NORMAL_TICK_MS = 100
_FAST_TICK_MS = 50


def format_clock_ms(remaining_ms: int | None) -> str:
    """Format milliseconds as ``MM:SS`` (or ``S.t`` under 10 seconds)."""
    if remaining_ms is None:
        return "∞"
    clamped = max(0, int(remaining_ms))
    if clamped < 10_000:
        tenths = clamped // 100
        return f"{tenths // 10}.{tenths % 10}"
    total_seconds = (clamped + 999) // 1000
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


class ClockController(QObject):
    """Tracks White and Black remaining time using monotonic timestamps."""

    updated = pyqtSignal(object, object)  # white_ms | None, black_ms | None
    flagged = pyqtSignal(object)  # chess.Color

    def __init__(
        self,
        parent=None,
        *,
        clock_fn: Callable[[], float] = time.monotonic,
    ):
        super().__init__(parent)
        self._clock_fn = clock_fn
        self._config = ClockConfig(None, 0)
        self._remaining: dict[chess.Color, int] = {chess.WHITE: 0, chess.BLACK: 0}
        self._active_color: chess.Color | None = None
        self._last_tick: float | None = None
        self._running = False
        self._timer = QTimer(self)
        self._timer.setInterval(_NORMAL_TICK_MS)
        self._timer.timeout.connect(self.tick)

    @property
    def enabled(self) -> bool:
        return self._config.enabled

    def configure(
        self,
        config: ClockConfig,
        *,
        white_remaining_ms: int | None = None,
        black_remaining_ms: int | None = None,
    ) -> None:
        self.stop()
        self._config = config
        if config.enabled and config.initial_seconds is not None:
            default_ms = config.initial_seconds * 1000
            self._remaining = {
                chess.WHITE: default_ms if white_remaining_ms is None else max(0, int(white_remaining_ms)),
                chess.BLACK: default_ms if black_remaining_ms is None else max(0, int(black_remaining_ms)),
            }
        else:
            self._remaining = {chess.WHITE: 0, chess.BLACK: 0}
        self._emit_updated()

    def remaining_ms(self, color: chess.Color) -> int | None:
        if not self._config.enabled:
            return None
        return self._remaining[color]

    def start_turn(self, color: chess.Color) -> None:
        if not self._config.enabled:
            return
        self._active_color = color
        self._last_tick = self._clock_fn()
        self._running = True
        self._sync_interval()
        if not self._timer.isActive():
            self._timer.start()
        self._emit_updated()

    def complete_move(self, color: chess.Color) -> None:
        """Deduct elapsed time, award increment to ``color``, and hand turn over."""
        if not self._config.enabled:
            return
        self.tick()
        if self._remaining[color] <= 0:
            return
        inc_ms = max(0, int(self._config.increment_seconds)) * 1000
        self._remaining[color] += inc_ms
        self.start_turn(not color)

    def pause(self) -> None:
        if not self._running:
            return
        self.tick()
        self._running = False
        self._last_tick = None
        self._timer.stop()

    def resume(self) -> None:
        if not self._config.enabled or self._active_color is None or self._running:
            return
        if self._remaining[self._active_color] <= 0:
            return
        self._last_tick = self._clock_fn()
        self._running = True
        self._sync_interval()
        self._timer.start()

    def stop(self) -> None:
        self._running = False
        self._active_color = None
        self._last_tick = None
        self._timer.stop()

    def tick(self) -> None:
        if not self._running or not self._config.enabled or self._active_color is None:
            return
        now = self._clock_fn()
        elapsed_ms = 0 if self._last_tick is None else max(0, int((now - self._last_tick) * 1000))
        self._last_tick = now
        color = self._active_color
        self._remaining[color] = max(0, self._remaining[color] - elapsed_ms)
        self._sync_interval()
        self._emit_updated()
        if self._remaining[color] <= 0:
            self.stop()
            self.flagged.emit(color)

    def _sync_interval(self) -> None:
        low = min(self._remaining[chess.WHITE], self._remaining[chess.BLACK]) < _LOW_TIME_MS
        target = _FAST_TICK_MS if low else _NORMAL_TICK_MS
        if self._timer.interval() != target:
            self._timer.setInterval(target)

    def _emit_updated(self) -> None:
        self.updated.emit(self.remaining_ms(chess.WHITE), self.remaining_ms(chess.BLACK))
