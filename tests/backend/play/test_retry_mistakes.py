# SPDX-License-Identifier: GPL-3.0-only
"""Tests for Retry Your Mistakes extraction, grading, driver, and progress store."""

from __future__ import annotations

import json
from pathlib import Path

import chess

from src.backend.play import (
    PlayProgressStore,
    RetryMistakesDriver,
    extract_mistakes_from_games,
    grade_mistake_attempt,
)


def _sample_game(
    *,
    game_id: str = "g1",
    white: str = "alice",
    black: str = "bob",
    status: str = "completed",
    source: str = "chesscom",
    chess960: bool = False,
    moves: list[dict] | None = None,
    timestamp: float = 100.0,
) -> dict:
    return {
        "id": game_id,
        "white": white,
        "black": black,
        "result": "1-0",
        "date": "2027.01.01",
        "opening": "Italian Game",
        "source": source,
        "analysis_status": status,
        "chess960": int(chess960),
        "timestamp": timestamp,
        "moves_json": json.dumps(moves or []),
    }


def _blunder_move(
    *,
    ply: int = 1,
    move_number: int = 1,
    fen_before: str = chess.STARTING_FEN,
    uci: str = "f2f3",
    san: str = "f3",
    best_move: str = "e2e4",
    classification: str = "Blunder",
    eval_before_cp: int = 20,
    eval_after_cp: int = -300,
    is_book_move: bool = False,
    multi_pvs: list[dict] | None = None,
) -> dict:
    return {
        "ply": ply,
        "move_number": move_number,
        "fen_before": fen_before,
        "uci": uci,
        "san": san,
        "best_move": best_move,
        "best_eval_cp": eval_before_cp,
        "eval_before_cp": eval_before_cp,
        "eval_after_cp": eval_after_cp,
        "classification": classification,
        "is_book_move": is_book_move,
        "multi_pvs": multi_pvs or [],
    }


def test_extracts_filters_sorts_and_accepts_multi_pv_alternatives():
    game = _sample_game(
        moves=[
            _blunder_move(
                ply=0,
                uci="f2f3",
                san="f3",
                best_move="e2e4",
                classification="Blunder",
                eval_before_cp=20,
                eval_after_cp=-300,
                multi_pvs=[
                    {"pv": ["e2e4"], "cp": 20},
                    {"pv": ["d2d4"], "cp": 10},  # within 30cp -> accepted
                    {"pv": ["a2a3"], "cp": -80},  # too weak -> rejected
                ],
            ),
            _blunder_move(
                ply=2,
                move_number=2,
                uci="g2g4",
                san="g4",
                best_move="d2d4",
                classification="Mistake",
                eval_before_cp=10,
                eval_after_cp=-140,
            ),
            _blunder_move(ply=4, is_book_move=True),  # skipped
        ]
    )
    report = extract_mistakes_from_games(
        [game],
        usernames=["alice"],
        severity="blunders_mistakes",
        order="worst",
    )
    assert report.analyzed_games == 1
    assert report.unanalyzed_games == 0
    assert len(report.items) == 2
    assert report.items[0].classification == "Blunder"
    assert report.items[0].acceptable_ucis == ("e2e4", "d2d4")
    assert grade_mistake_attempt(report.items[0], chess.Move.from_uci("e2e4")) == "solved"
    assert grade_mistake_attempt(report.items[0], chess.Move.from_uci("d2d4")) == "solved"
    assert grade_mistake_attempt(report.items[0], chess.Move.from_uci("f2f3")) == "repeated"
    assert grade_mistake_attempt(report.items[0], chess.Move.from_uci("a2a3")) == "incorrect"


def test_single_game_engine_match_preserves_user_side_flag():
    """Per-game extraction must not mark Stockfish's blunder as a user mistake."""
    board_after_e4 = chess.Board()
    board_after_e4.push_san("e4")
    game = _sample_game(
        game_id="eng-1",
        white="You",
        black="Stockfish 1500",
        source="chessAnalyzer",
        moves=[
            _blunder_move(
                ply=0,
                move_number=1,
                fen_before=chess.STARTING_FEN,
                uci="f2f3",
                san="f3",
                best_move="e2e4",
                classification="Blunder",
            ),
            _blunder_move(
                ply=1,
                move_number=1,
                fen_before=board_after_e4.fen(),
                uci="h7h5",
                san="h5",
                best_move="e7e5",
                classification="Blunder",
            ),
        ],
    )
    report = extract_mistakes_from_games(
        [game],
        usernames=[],
        severity="all",
        include_both_sides=True,
        game_id="eng-1",
    )
    by_ply = {item.ply: item for item in report.items}
    assert by_ply[0].player_color is chess.WHITE
    assert by_ply[0].is_user_mistake is True
    assert by_ply[1].player_color is chess.BLACK
    assert by_ply[1].is_user_mistake is False

    driver = RetryMistakesDriver(report.items[0])
    assert driver.on_user_move(chess.Board(), chess.Move.from_uci("e2e4")).session_ended is True
    assert driver.on_user_move(chess.Board(), chess.Move.from_uci("f2f3")).feedback == "repeated"


def test_progress_store_aggregates_per_game_counts(tmp_path: Path):
    store = PlayProgressStore(path=tmp_path / "progress.json")
    store.record_mistake_result("g1:2", solved=True, first_try=True)
    store.record_mistake_result("g1:4", solved=False, first_try=False, revealed=True)
    store.record_mistake_result("g2:6", solved=True, first_try=False)

    store.record_game_totals({"g1": 5, "g2": 1})
    by_game = store.game_progress_map()
    assert by_game["g1"] == {"solved": 1, "revealed": 1, "attempted": 2, "total": 5}
    assert by_game["g2"] == {"solved": 1, "revealed": 0, "attempted": 1, "total": 1}


def test_game_has_user_mistakes_ignores_opponent_only_blunders():
    from types import SimpleNamespace

    from src.backend.play import game_has_user_mistakes

    clean_game = SimpleNamespace(
        status="completed",
        metadata=SimpleNamespace(white="alice", black="bob", source="chesscom"),
        moves=[
            SimpleNamespace(
                classification="Best",
                is_book_move=False,
                fen_before=chess.STARTING_FEN,
            ),
            SimpleNamespace(
                classification="Blunder",
                is_book_move=False,
                fen_before="rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
            ),
        ],
    )
    assert game_has_user_mistakes(clean_game, ["alice"]) is False
    assert game_has_user_mistakes(clean_game, ["bob"]) is True


def test_empty_state_reports_unanalyzed_and_narrow_filter():
    unanalyzed = _sample_game(status="not_started")
    r_un = extract_mistakes_from_games([unanalyzed], usernames=["alice"])
    assert r_un.total_games == 1
    assert r_un.analyzed_games == 0
    assert r_un.unanalyzed_games == 1
    assert r_un.items == ()

    only_inacc = _sample_game(
        moves=[_blunder_move(classification="Inaccuracy", eval_after_cp=-50)]
    )
    r_narrow = extract_mistakes_from_games(
        [only_inacc], usernames=["alice"], severity="blunders"
    )
    assert r_narrow.items == ()
    assert r_narrow.available_by_severity["Inaccuracy"] == 1

    r_all = extract_mistakes_from_games(
        [only_inacc], usernames=["alice"], severity="all"
    )
    assert len(r_all.items) == 1


def test_engine_game_excluded_unless_opted_in():
    eng = _sample_game(
        white="You",
        black="Stockfish 1500",
        source="chessAnalyzer",
        moves=[_blunder_move()],
    )
    assert extract_mistakes_from_games([eng], usernames=["alice"]).items == ()
    included = extract_mistakes_from_games(
        [eng], usernames=["alice"], include_engine_games=True
    )
    assert len(included.items) == 1


def test_progress_store_persists_stats_atomically(tmp_path: Path):
    store = PlayProgressStore(tmp_path / "play_progress.json")
    store.record_mistake_result("g1:0", solved=True, first_try=True)
    store.record_mistake_result("g1:2", solved=False, first_try=False, revealed=True)
    stats = store.mistake_stats()
    assert stats.fixed_count == 1
    assert stats.attempted_count == 2
    assert stats.first_try_count == 1
    assert stats.accuracy_pct == 50.0
    assert store.solved_keys() == {"g1:0"}


def test_filter_and_sort_scales_to_10000_items_and_excludes_solved():
    from src.backend.play import MistakeItem, filter_and_sort_mistakes

    items = [
        MistakeItem(
            game_id=f"g{i // 20}",
            ply=i % 20,
            move_number=(i % 20) + 1,
            chess960=False,
            player_color=chess.WHITE,
            fen_before=chess.STARTING_FEN,
            prev_move_uci=None,
            played_uci="f2f3",
            played_san="f3",
            best_uci="e2e4",
            best_san="e4",
            acceptable_ucis=("e2e4",),
            classification="Blunder" if i % 3 == 0 else "Mistake",
            eval_loss_cp=float(i % 500),
            white="alice",
            black="bob",
            date="2027.01.01",
            opening="",
            timestamp=float(i),
            is_user_mistake=(i % 2 == 0),
        )
        for i in range(10_000)
    ]
    exclude = {items[0].item_key, items[2].item_key}
    filtered, available = filter_and_sort_mistakes(
        items,
        severity="blunders",
        order="worst",
        include_both_sides=False,
        exclude_keys=exclude,
    )
    assert filtered
    assert all(m.is_user_mistake for m in filtered)
    assert all(m.item_key not in exclude for m in filtered)
    assert filtered[0].eval_loss_cp >= filtered[-1].eval_loss_cp
    assert available["Blunder"] == len(filtered)
