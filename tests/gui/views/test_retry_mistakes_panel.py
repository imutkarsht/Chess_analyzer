# SPDX-License-Identifier: GPL-3.0-only
"""GUI tests for RetryMistakesPanel empty states, hints, answer, and grading."""

from __future__ import annotations

import json
from pathlib import Path

import chess

from src.backend.play import PlayProgressStore
from src.gui.views.play.retry_panel import RetryMistakesPanel
from tests.support.fakes import make_config


class _FakeHistory:
    def __init__(self, games: list[dict]):
        self._games = games

    def get_all_games(self) -> list[dict]:
        return list(self._games)


def _analyzed_game() -> dict:
    moves = [
        {
            "ply": 0,
            "move_number": 1,
            "fen_before": chess.STARTING_FEN,
            "uci": "f2f3",
            "san": "f3",
            "best_move": "e2e4",
            "best_eval_cp": 25,
            "eval_before_cp": 25,
            "eval_after_cp": -280,
            "classification": "Blunder",
            "is_book_move": False,
            "explanation": "Control the center immediately.",
        }
    ]
    return {
        "id": "game-1",
        "white": "alice",
        "black": "bob",
        "result": "0-1",
        "date": "2027.01.01",
        "opening": "Barnes Opening",
        "source": "chesscom",
        "analysis_status": "completed",
        "chess960": 0,
        "timestamp": 100.0,
        "moves_json": json.dumps(moves),
    }


def test_retry_panel_empty_states(qapp, qtbot, tmp_path: Path):
    panel = RetryMistakesPanel(
        config_manager=make_config(),
        history_manager=_FakeHistory([]),
        progress_store=PlayProgressStore(tmp_path / "p1.json"),
    )
    qtbot.addWidget(panel)
    panel.reload_corpus(sync=True)
    assert not panel._empty_card.isHidden()
    assert panel._actions_wrap.isHidden()

    panel.history_manager = _FakeHistory(
        [{"id": "u1", "white": "alice", "black": "bob", "analysis_status": "not_started"}]
    )
    panel.reload_corpus(sync=True)
    assert not panel._empty_card.isHidden()
    assert "1" in panel._empty_body.text()


def test_retry_panel_hint_repeated_and_solve_flow(qapp, qtbot, tmp_path: Path):
    store = PlayProgressStore(tmp_path / "p2.json")
    panel = RetryMistakesPanel(
        config_manager=make_config(chesscom_username="alice"),
        history_manager=_FakeHistory([_analyzed_game()]),
        progress_store=store,
    )
    qtbot.addWidget(panel)
    panel.reload_corpus(sync=True)

    assert panel._empty_card.isHidden()
    assert panel._progress_badge.text() == "1 / 1"

    # Two-stage hint highlights piece then move.
    panel._show_hint()
    assert panel.board._premove_squares == (chess.E2, chess.E2)
    panel._show_hint()
    assert panel.board._premove_squares == (chess.E2, chess.E4)

    # Playing the original blunder flashes red squares, gives feedback, and resets.
    panel.board.board.push_uci("f2f3")
    panel._on_user_move_made(panel.board.board.fen())
    assert panel._item_resolved is False
    assert panel.board._premove_squares == (chess.F2, chess.F3)
    panel._reset_board_to_item(panel._current_item())
    assert panel.board.board.fen() == chess.STARTING_FEN

    # Playing best move solves and records progress (not first try).
    panel.board.board.push_uci("e2e4")
    panel._on_user_move_made(panel.board.board.fen())
    assert panel._item_resolved is True
    stats = store.mistake_stats()
    assert stats.fixed_count == 1
    assert stats.first_try_count == 0
    assert stats.accuracy_pct == 0.0
