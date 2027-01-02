# SPDX-License-Identifier: GPL-3.0-only
"""Multi-move tactical puzzle driver implementing PlayModeDriver."""

from __future__ import annotations

import chess

from src.backend.play.models import PlayMode
from src.backend.play.puzzles import PuzzleItem, grade_puzzle_move
from src.backend.play.session import DriverAction


class PuzzleDriver:
    """Tracks multi-move solution progress and auto-reply steps for one puzzle."""

    mode = PlayMode.PUZZLE

    def __init__(self, item: PuzzleItem):
        self.item = item
        self.step = 0
        self.pending_reply_uci: str | None = None

    def on_user_move(self, board: chess.Board, move: chess.Move) -> DriverAction:
        # ``PlaySession.submit_user_move`` pushes ``move`` before calling us,
        # so reconstruct the pre-move board cleanly when grading mate-in-1.
        before = board.copy(stack=True)
        if before.move_stack:
            before.pop()
        verdict, reply_uci = grade_puzzle_move(self.item, before, move, self.step)
        if verdict == "solved":
            self.step = len(self.item.solution_ucis)
            self.pending_reply_uci = None
            return DriverAction(accepted=True, feedback="solved", session_ended=True)
        if verdict == "continue":
            self.pending_reply_uci = reply_uci
            self.step += 2
            return DriverAction(accepted=True, feedback="continue", session_ended=False)
        return DriverAction(accepted=False, feedback=verdict, session_ended=False)

    def can_takeback(self, _board: chess.Board) -> bool:
        return False

    def takeback_plies(self, _board: chess.Board, *, engine_busy: bool) -> int:
        return 0
