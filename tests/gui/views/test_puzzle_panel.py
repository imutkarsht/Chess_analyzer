# SPDX-License-Identifier: GPL-3.0-only
"""GUI tests for PuzzlePanel multi-move solving, hints, empty states, and Hub KPIs."""

from __future__ import annotations

import json
from pathlib import Path

import chess

from src.backend.play import PlayProgressStore
from src.gui.views.play import PlayView, PuzzlePanel
from tests.support.fakes import make_config


class _FakeHistory:
    def __init__(self, games: list[dict]):
        self._games = games

    def get_all_games(self):
        return list(self._games)

    def get_game_summaries(self):
        return []


def _mate_in_3_game() -> dict:
    fen = "6k1/5pp1/7p/8/8/5Q2/5PPP/4R1K1 w - - 0 1"
    pv = ["e1e8", "g8h7", "f3f5", "g7g6", "f5f7"]
    return {
        "id": "gp1",
        "white": "alice",
        "black": "bob",
        "result": "1-0",
        "date": "2027.01.02",
        "opening": "Endgame Study",
        "source": "chesscom",
        "analysis_status": "completed",
        "chess960": 0,
        "timestamp": 200.0,
        "summary_json": "",
        "moves_json": json.dumps(
            [
                {
                    "ply": 40,
                    "move_number": 21,
                    "fen_before": fen,
                    "uci": "g1f1",
                    "san": "Kf1",
                    "best_move": "e1e8",
                    "pv": pv,
                    "classification": "Blunder",
                    "eval_before_mate": 3,
                    "eval_after_cp": 200,
                    "multi_pvs": [
                        {"pv": pv, "mate": 3, "cp": 99700},
                        {"pv": ["f3a8"], "cp": 400},
                    ],
                }
            ]
        ),
    }


def test_puzzle_panel_multimove_solve_hints_and_handoff(
    tmp_path: Path, qtbot
):
    store = PlayProgressStore(path=tmp_path / "progress.json")
    cfg = make_config({"chesscom_username": "alice"})
    panel = PuzzlePanel(
        config_manager=cfg,
        history_manager=_FakeHistory([_mate_in_3_game()]),
        progress_store=store,
    )
    qtbot.addWidget(panel)
    panel.reload_corpus(sync=True)

    assert len(panel._queue) == 1
    assert panel._progress_badge.text() == "1 / 1"
    # Theme chips must stay hidden while solving so we do not spoil the tactic.
    assert panel._theme_tags_host.isHidden() is True
    assert panel.btn_play_here.isEnabled() is False

    # Stage 1 hint highlights source square in accent; stage 2 draws arrow.
    panel._show_hint()
    assert panel.board._premove_color_attr == "COLOR_ACCENT"
    panel._show_hint()
    assert panel.board.best_move_uci == "e1e8"

    # Play the 1st correct move (e1e8) -> continue + opponent reply g8h7.
    mv1 = chess.Move.from_uci("e1e8")
    panel.board.board.push(mv1)
    panel._on_user_move_made(panel.board.board.fen())
    assert panel._item_resolved is False
    assert panel.board._premove_color_attr == "COLOR_ENGINE_READY"
    # Trigger opponent reply synchronously (no real sleeps/qWaits).
    panel._play_opponent_reply(panel._step_seq, panel._queue[0], "g8h7")

    # Play the 2nd correct move (f3f5) -> continue + reply g7g6.
    mv2 = chess.Move.from_uci("f3f5")
    panel.board.board.push(mv2)
    panel._on_user_move_made(panel.board.board.fen())
    panel._play_opponent_reply(panel._step_seq, panel._queue[0], "g7g6")

    # Final move (f5f7) -> solved, theme tags revealed, Play from here enabled.
    mv3 = chess.Move.from_uci("f5f7")
    panel.board.board.push(mv3)
    panel._on_user_move_made(panel.board.board.fen())
    assert panel._item_resolved is True
    assert panel._theme_tags_host.isHidden() is False
    assert panel.btn_play_here.isEnabled() is True
    assert store.puzzle_stats().solved_count == 1
    assert store.puzzle_stats().streak == 1

    emitted_analysis = []
    emitted_play = []
    panel.open_analysis_move_requested.connect(
        lambda gid, ply, fen, uci: emitted_analysis.append((gid, ply, fen, uci))
    )
    panel.play_position_requested.connect(
        lambda fen, c960: emitted_play.append((fen, c960))
    )
    panel._open_in_analysis()
    panel._play_from_here()
    assert len(emitted_analysis) == 1
    assert emitted_analysis[0][3] == "e1e8"
    assert len(emitted_play) == 1

    # Re-applying filters with Hide solved ON shows the All caught up empty state.
    panel._apply_filters()
    assert panel._empty_card.isHidden() is False
    assert "caught up" in panel._empty_title.text().lower()


def test_puzzle_panel_empty_states_and_hub_kpi(tmp_path: Path, qtbot, monkeypatch):
    monkeypatch.setattr(
        "src.backend.play.ongoing_store.get_user_data_dir", lambda: str(tmp_path)
    )
    monkeypatch.setattr(
        "src.backend.play.progress_store.get_user_data_dir", lambda: str(tmp_path)
    )
    cfg = make_config({"chesscom_username": "alice"})
    view = PlayView(
        engine_path="",
        config_manager=cfg,
        history_manager=_FakeHistory([]),
    )
    qtbot.addWidget(view)

    # Empty history shows no-games state.
    view.puzzle_panel.reload_corpus(sync=True)
    assert view.puzzle_panel._empty_card.isHidden() is False
    assert "history" in view.puzzle_panel._empty_title.text().lower()

    # Hub KPI updates when puzzle progress is recorded.
    view._progress_store.record_puzzle_result("gp1:40", solved=True, first_try=True)
    view._progress_store.record_puzzle_theme_counts(
        {"fork": 12, "pin": 9, "defensive_move": 7},
        total_puzzles=28,
        solved_by_theme={"fork": 2},
    )
    view._refresh_hub_stats()
    assert view.hub._stat_values["puzzles"].text() == "1"
    assert view.hub._stat_subs["puzzles"].text() == "Streak 1 · Best 1"
    assert view.hub._stat_values["accuracy"].text() == "100%"
    assert view.hub._stat_subs["accuracy"].text() == "Puzzles 100%"
    assert view.hub._puzzles_ready_badge.text() == "28 ready"
    assert view.hub._themes_flow.count() == 3
    clicked_themes: list[str] = []
    view.hub.puzzle_theme_requested.connect(clicked_themes.append)
    first_chip = view.hub._themes_flow.itemAt(0).widget()
    assert first_chip is not None
    assert "2/12" in first_chip.text()
    first_chip.click()
    assert clicked_themes == ["fork"]

    # Record by Strength renders cleanly when populated.
    view.hub.set_elo_records([("Stockfish 1500", 2, 1, 1)])
    assert view.hub._elo_box.isHidden() is False
    view.shutdown()


def test_play_defaults_apply_to_setup_retry_and_puzzles(qtbot, tmp_path, monkeypatch):
    """Play & Learn Settings defaults propagate to Setup, Retry Mistakes, and Puzzles."""
    monkeypatch.setattr(
        "src.backend.play.progress_store.get_user_data_dir", lambda: str(tmp_path)
    )
    cfg = make_config(
        {
            "play_default_elo": 2100,
            "play_default_clock": "10+0",
            "play_default_eval_bar": True,
            "play_default_premoves": False,
            "play_default_takebacks": False,
            "play_batch_size": 30,
            "play_hide_solved_default": False,
            "play_animate_intro": False,
        }
    )
    view = PlayView(
        engine_path="",
        config_manager=cfg,
        history_manager=_FakeHistory([]),
    )
    qtbot.addWidget(view)

    setup = view.setup_panel
    assert setup.elo_slider.value() == 2100
    assert setup.clock_control.value() == "10+0"
    assert setup.chk_eval_bar.isChecked() is True
    assert setup.chk_premoves.isChecked() is False
    assert setup.chk_takebacks.isChecked() is False

    assert view.retry_panel._batch_size() == 30
    assert view.retry_panel.chk_hide_solved.isChecked() is False

    assert view.puzzle_panel._batch_size() == 30
    assert view.puzzle_panel.chk_hide_solved.isChecked() is False
    view.shutdown()


def test_puzzle_panel_reuses_in_memory_and_disk_cache(qtbot, tmp_path: Path):
    """Repeated opens skip DB blob reads until history invalidates the cache."""

    class _CachedHistory:
        def __init__(self, games: list[dict]):
            self._games = games
            self.fetch_calls = 0

        def get_puzzle_corpus_signature(self):
            return (len(self._games), len(self._games), 0, len(self._games), 200.0, 20)

        def get_games_for_puzzles(self, *, game_id=None):
            self.fetch_calls += 1
            return list(self._games)

    history = _CachedHistory([_mate_in_3_game()])
    store = PlayProgressStore(path=tmp_path / "progress.json")
    cfg = make_config({"chesscom_username": "alice"})

    panel = PuzzlePanel(
        config_manager=cfg,
        history_manager=history,
        progress_store=store,
    )
    qtbot.addWidget(panel)

    panel.reload_corpus(sync=True)
    assert history.fetch_calls == 1
    assert panel._report is not None and len(panel._report.items) == 1

    # Second open hits in-memory cache.
    panel.reload_corpus(sync=True)
    assert history.fetch_calls == 1

    # New panel hits disk cache (zero DB blob read).
    panel2 = PuzzlePanel(
        config_manager=cfg,
        history_manager=history,
        progress_store=store,
    )
    qtbot.addWidget(panel2)
    panel2.reload_corpus(sync=True)
    assert history.fetch_calls == 1
    assert panel2._report is not None and len(panel2._report.items) == 1

    # Explicit invalidation forces a fresh DB read.
    panel2.invalidate_corpus()
    panel2.reload_corpus(sync=True)
    assert history.fetch_calls == 2

