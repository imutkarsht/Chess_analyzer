# SPDX-License-Identifier: GPL-3.0-only
"""Retry Your Mistakes mode driver."""

from __future__ import annotations

import chess

from src.backend.play.mistakes import MistakeItem, grade_mistake_attempt
from src.backend.play.models import PlayMode
from src.backend.play.session import DriverAction


class RetryMistakesDriver:
    """Evaluates single-position retries against stored engine best moves."""

    mode = PlayMode.RETRY_MISTAKES

    def __init__(self, item: MistakeItem):
        self.item = item

    def on_user_move(self, _board: chess.Board, move: chess.Move) -> DriverAction:
        verdict = grade_mistake_attempt(self.item, move)
        if verdict == "solved":
            return DriverAction(accepted=True, feedback="solved", session_ended=True)
        return DriverAction(accepted=False, feedback=verdict, session_ended=False)

    def can_takeback(self, _board: chess.Board) -> bool:
        return False

    def takeback_plies(self, _board: chess.Board, *, engine_busy: bool) -> int:
        return 0
