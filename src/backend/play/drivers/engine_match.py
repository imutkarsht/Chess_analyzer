# SPDX-License-Identifier: GPL-3.0-only
"""Play vs Engine mode driver."""

from __future__ import annotations

import chess

from src.backend.play.models import PlayMode
from src.backend.play.session import DriverAction


class EngineMatchDriver:
    """Drives turn-based sparring between the user and Stockfish."""

    mode = PlayMode.ENGINE_MATCH

    def __init__(
        self,
        *,
        player_color: chess.Color,
        allow_takebacks: bool = True,
    ):
        self.player_color = player_color
        self.allow_takebacks = allow_takebacks

    def on_user_move(self, board: chess.Board, _move: chess.Move) -> DriverAction:
        return DriverAction(
            accepted=True,
            request_engine_reply=board.turn != self.player_color,
        )

    def can_takeback(self, board: chess.Board) -> bool:
        return self.allow_takebacks and bool(board.move_stack)

    def takeback_plies(self, board: chess.Board, *, engine_busy: bool) -> int:
        if not board.move_stack:
            return 0
        # If the user cancels while Stockfish is thinking, pop just the user's move.
        if engine_busy or board.turn != self.player_color:
            return 1
        # Otherwise pop the engine reply + the user's previous move together.
        return 2 if len(board.move_stack) >= 2 else 1

    @staticmethod
    def should_accept_draw(
        *,
        ply_count: int,
        last_eval_cp: int | None,
        last_eval_mate: int | None,
        engine_color: chess.Color,
    ) -> bool:
        """Accept draw offers when the engine is drawn or worse after move 20."""
        if ply_count < 40 or last_eval_cp is None or last_eval_mate is not None:
            return False
        engine_cp = last_eval_cp if engine_color is chess.WHITE else -last_eval_cp
        return engine_cp <= 30
