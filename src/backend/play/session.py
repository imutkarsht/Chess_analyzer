# SPDX-License-Identifier: GPL-3.0-only
"""Core PlaySession state machine and shared PlayModeDriver contract."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import chess
import chess.pgn

from src.backend.domain.termination import detect_termination
from src.backend.play.models import PlayMode, SessionResult, SessionStatus


@dataclass(frozen=True)
class DriverAction:
    """Instruction returned by a mode driver after a user move."""

    accepted: bool
    request_engine_reply: bool = False
    feedback: str = ""
    session_ended: bool = False


class PlayModeDriver(Protocol):
    """Contract shared across Play vs Engine, Retry Mistakes, and Puzzles."""

    mode: PlayMode

    def on_user_move(self, board: chess.Board, move: chess.Move) -> DriverAction: ...

    def can_takeback(self, board: chess.Board) -> bool: ...

    def takeback_plies(self, board: chess.Board, *, engine_busy: bool) -> int: ...


def build_pgn_from_board(
    board: chess.Board,
    *,
    starting_fen: str = chess.STARTING_FEN,
    chess960: bool = False,
    white_name: str = "White",
    black_name: str = "Black",
    result: str = "*",
    termination_desc: str = "",
    time_control: str = "-",
    opening: str = "",
    event: str = "Play vs Engine",
    site: str = "Chess Analyzer Pro",
) -> str:
    """Export a clean canonical PGN from a live board using python-chess."""
    game = chess.pgn.Game.from_board(board)
    game.headers["Event"] = event
    game.headers["Site"] = site
    now_utc = datetime.now(timezone.utc)
    game.headers["Date"] = datetime.now().strftime("%Y.%m.%d")
    game.headers["UTCDate"] = now_utc.strftime("%Y.%m.%d")
    game.headers["UTCTime"] = now_utc.strftime("%H:%M:%S")
    game.headers["White"] = white_name
    game.headers["Black"] = black_name
    game.headers["Result"] = result
    game.headers["TimeControl"] = time_control
    if opening:
        game.headers["Opening"] = opening
    if termination_desc:
        game.headers["Termination"] = termination_desc
    if chess960:
        game.headers["Variant"] = "Chess960"
    if starting_fen != chess.STARTING_FEN:
        game.headers["SetUp"] = "1"
        game.headers["FEN"] = starting_fen
    return str(game)


class PlaySession:
    """Qt-free session controller shared by all Play & Learn modes."""

    def __init__(
        self,
        *,
        starting_fen: str = chess.STARTING_FEN,
        chess960: bool = False,
        driver: PlayModeDriver,
        moves_uci: tuple[str, ...] = (),
    ):
        self.starting_fen = starting_fen
        self.chess960 = chess960
        self.driver = driver
        self.board = chess.Board(starting_fen, chess960=chess960)
        for uci in moves_uci:
            self.board.push_uci(uci)

        self._active = True
        self._paused = False
        self._result: str | None = None
        self._termination: str | None = None
        self._termination_desc: str = ""
        self._winner: chess.Color | None = None
        self._sync_auto_terminal()

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def is_ended(self) -> bool:
        return self._result is not None

    def set_paused(self, paused: bool) -> None:
        if not self.is_ended:
            self._paused = bool(paused)

    def moves_uci(self) -> tuple[str, ...]:
        return tuple(m.uci() for m in self.board.move_stack)

    def _claimable_draw(self) -> str | None:
        if self.is_ended:
            return None
        if self.board.can_claim_threefold_repetition():
            return "threefold_repetition"
        if self.board.can_claim_fifty_moves():
            return "fifty_moves"
        return None

    def _sync_auto_terminal(self) -> None:
        """Detect automatic terminal board states including threefold & 50-move draws."""
        b = self.board
        if b.can_claim_threefold_repetition():
            self._winner = None
            self._result = "1/2-1/2"
            self._termination = "threefold_repetition"
            self._termination_desc = "Draw by threefold repetition"
            self._active = False
            self._paused = False
            return
        if b.can_claim_fifty_moves():
            self._winner = None
            self._result = "1/2-1/2"
            self._termination = "fifty_moves"
            self._termination_desc = "Draw by fifty-move rule"
            self._active = False
            self._paused = False
            return
        if (
            b.is_checkmate()
            or b.is_stalemate()
            or b.is_insufficient_material()
            or b.is_fivefold_repetition()
            or b.is_seventyfive_moves()
        ):
            if b.is_checkmate():
                self._winner = not b.turn
                self._result = "1-0" if self._winner is chess.WHITE else "0-1"
            else:
                self._winner = None
                self._result = "1/2-1/2"
            term_mode, desc = detect_termination(
                headers={"Result": self._result, "White": "White", "Black": "Black"},
                moves=[],
                starting_fen=self.starting_fen,
                chess960=self.chess960,
                board=b,
            )
            self._termination = term_mode
            self._termination_desc = desc
            self._active = False
            self._paused = False

    def status(self) -> SessionStatus:
        return SessionStatus(
            is_active=self._active,
            is_paused=self._paused,
            turn=self.board.turn,
            in_check=self.board.is_check(),
            result=self._result,
            termination=self._termination,
            termination_description=self._termination_desc,
            winner=self._winner,
            claimable_draw=self._claimable_draw(),
            ply_count=len(self.board.move_stack),
        )

    def submit_user_move(self, move: chess.Move) -> DriverAction:
        if not self._active or self._paused or self.is_ended:
            return DriverAction(accepted=False)
        if move not in self.board.legal_moves:
            return DriverAction(accepted=False)
        self.board.push(move)
        self._sync_auto_terminal()
        if self.is_ended:
            return DriverAction(accepted=True, session_ended=True)
        return self.driver.on_user_move(self.board, move)

    def apply_engine_move(self, uci: str) -> bool:
        if not self._active or self.is_ended:
            return False
        move = chess.Move.from_uci(uci)
        if move not in self.board.legal_moves:
            return False
        self.board.push(move)
        self._sync_auto_terminal()
        return True

    def takeback(self, *, engine_busy: bool = False) -> int:
        if self.is_ended or not self.driver.can_takeback(self.board):
            return 0
        plies = self.driver.takeback_plies(self.board, engine_busy=engine_busy)
        popped = 0
        while popped < plies and self.board.move_stack:
            self.board.pop()
            popped += 1
        return popped

    def claim_draw(self) -> bool:
        claimable = self._claimable_draw()
        if claimable is None:
            return False
        self._result = "1/2-1/2"
        self._winner = None
        self._termination = claimable
        self._termination_desc = (
            "Drawn by threefold repetition"
            if claimable == "threefold_repetition"
            else "Drawn by 50-move rule"
        )
        self._active = False
        self._paused = False
        return True

    def resign(self, resigning_color: chess.Color) -> None:
        if self.is_ended:
            return
        self._winner = not resigning_color
        self._result = "1-0" if self._winner is chess.WHITE else "0-1"
        self._termination = "resignation"
        winner_name = "White" if self._winner is chess.WHITE else "Black"
        self._termination_desc = f"{winner_name} won by resignation"
        self._active = False
        self._paused = False

    def agree_draw(self) -> None:
        if self.is_ended:
            return
        self._result = "1/2-1/2"
        self._winner = None
        self._termination = "agreement"
        self._termination_desc = "Drawn by agreement"
        self._active = False
        self._paused = False

    def flag(self, flagged_color: chess.Color) -> None:
        """End match on timeout, respecting insufficient-material draw rule."""
        if self.is_ended:
            return
        opponent = not flagged_color
        if self.board.has_insufficient_material(opponent):
            self._result = "1/2-1/2"
            self._winner = None
            self._termination = "timeout_insufficient"
            self._termination_desc = "Drawn on time (insufficient material)"
        else:
            self._winner = opponent
            self._result = "1-0" if opponent is chess.WHITE else "0-1"
            winner_name = "White" if opponent is chess.WHITE else "Black"
            self._termination = "timeout"
            self._termination_desc = f"{winner_name} won on time"
        self._active = False
        self._paused = False

    def build_result(
        self,
        *,
        player_color: chess.Color,
        white_name: str,
        black_name: str,
        opponent_label: str,
        time_control: str = "-",
        opening: str = "",
        final_eval_cp: int | None = None,
        final_eval_mate: int | None = None,
    ) -> SessionResult | None:
        if not self.is_ended or self._result is None:
            return None
        pgn = build_pgn_from_board(
            self.board,
            starting_fen=self.starting_fen,
            chess960=self.chess960,
            white_name=white_name,
            black_name=black_name,
            result=self._result,
            termination_desc=self._termination_desc,
            time_control=time_control,
            opening=opening,
        )
        return SessionResult(
            result=self._result,
            termination=self._termination or "unknown",
            description=self._termination_desc,
            winner=self._winner,
            moves_played=len(self.board.move_stack),
            player_color=player_color,
            opponent_label=opponent_label,
            pgn=pgn,
            final_eval_cp=final_eval_cp,
            final_eval_mate=final_eval_mate,
        )
