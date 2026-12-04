# SPDX-License-Identifier: GPL-3.0-only
"""Canonical model factories for tests.

Every factory has a useful default and accepts keyword overrides. Tests should
build model graphs through these helpers instead of repeating constructor
boilerplate.
"""

from __future__ import annotations

from typing import Any

from src.backend.models.import_candidates import GameCandidate
from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis

STARTING_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
AFTER_E4_FEN = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
BASIC_PGN = "1. e4 e5 1-0"


def make_metadata(**overrides: Any) -> GameMetadata:
    values: dict[str, Any] = {
        "white": "Alice",
        "black": "Bob",
        "event": "Test Event",
        "date": "2024.01.01",
        "result": "1-0",
        "headers": {},
        "white_elo": "1500",
        "black_elo": "1400",
        "source": "chesscom",
    }
    values.update(overrides)
    return GameMetadata(**values)


def make_move(**overrides: Any) -> MoveAnalysis:
    values: dict[str, Any] = {
        "move_number": 1,
        "ply": 1,
        "san": "e4",
        "uci": "e2e4",
        "fen_before": STARTING_FEN,
        "eval_before_cp": 20,
        "eval_after_cp": 25,
        "classification": "Best",
    }
    values.update(overrides)
    return MoveAnalysis(**values)


def make_game(**overrides: Any) -> GameAnalysis:
    values: dict[str, Any] = {
        "game_id": "game-1",
        "metadata": make_metadata(),
        "moves": [make_move()],
        "summary": {},
        "ai_summary": None,
        "pgn_content": BASIC_PGN,
    }
    values.update(overrides)
    return GameAnalysis(**values)


def make_candidate(**overrides: Any) -> GameCandidate:
    values: dict[str, Any] = {
        "candidate_id": 1,
        "source": "lichess",
        "white": "Alice",
        "black": "Bob",
        "date": "2024.05.01",
        "result": "1-0",
        "time_class": "Blitz",
        "event": "Test Event",
        "opening": "C50",
        "white_elo": "1500",
        "black_elo": "1400",
        "move_count": 1,
        "pgn": BASIC_PGN,
    }
    values.update(overrides)
    return GameCandidate(**values)
