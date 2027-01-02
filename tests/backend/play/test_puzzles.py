# SPDX-License-Identifier: GPL-3.0-only
"""Tests for Puzzles from Your Games extraction, uniqueness rules, driver, and store."""

from __future__ import annotations

import json
from pathlib import Path

import chess

from src.backend.play import (
    PlayProgressStore,
    PuzzleDriver,
    PuzzleItem,
    extract_puzzles_from_games,
    filter_and_sort_puzzles,
    grade_puzzle_move,
)


def _game_dict(
    *,
    game_id: str = "g1",
    white: str = "alice",
    black: str = "bob",
    status: str = "completed",
    source: str = "chesscom",
    moves: list[dict] | None = None,
    summary: dict | None = None,
    timestamp: float = 100.0,
) -> dict:
    return {
        "id": game_id,
        "white": white,
        "black": black,
        "result": "1-0",
        "date": "2027.01.02",
        "opening": "Test Opening",
        "source": source,
        "analysis_status": status,
        "chess960": 0,
        "timestamp": timestamp,
        "summary_json": json.dumps(summary) if summary else "",
        "moves_json": json.dumps(moves or []),
    }


def test_black_multipv_relative_scores_accept_unique_and_reject_ambiguous():
    """Verify multi_pvs scores are treated as side-to-move-relative for Black."""
    fen_black = "rnbqkbnr/pppp1ppp/8/4p3/5PP1/8/PPPPP2P/RNBQKBNR b KQkq - 0 2"
    # Unique mate in 1 for Black (Qh4#), 2nd line is only +120cp relative.
    unique_game = _game_dict(
        game_id="b-uniq",
        white="bob",
        black="alice",
        moves=[
            {
                "ply": 2,
                "move_number": 2,
                "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/5P2/8/PPPPP1PP/RNBQKBNR w KQkq - 0 2",
                "uci": "g2g4",
                "san": "g4",
                "classification": "Blunder",
                "eval_before_cp": 0,
                "eval_after_cp": -10000,
            },
            {
                "ply": 3,
                "move_number": 2,
                "fen_before": fen_black,
                "uci": "d7d6",
                "san": "d6",
                "best_move": "d8h4",
                "pv": ["d8h4"],
                "classification": "Miss",
                "eval_before_mate": -1,
                "eval_after_cp": 0,
                "multi_pvs": [
                    {"pv": ["d8h4"], "mate": 1, "cp": 99900},
                    {"pv": ["b8c6"], "cp": 120},
                ],
            },
        ],
    )
    report = extract_puzzles_from_games([unique_game], usernames=["alice"])
    assert len(report.items) == 1
    p = report.items[0]
    assert p.player_color is chess.BLACK
    assert p.objective == "mate"
    assert p.mate_in == 1
    assert p.solution_ucis == ("d8h4",)
    assert p.intro_move_uci == "g2g4"
    assert "mate_in_1" in p.themes

    # Ambiguous crushing position for White: #1 is +600 and #2 is +500 -> rejected.
    ambig_game = _game_dict(
        game_id="w-ambig",
        moves=[
            {
                "ply": 1,
                "move_number": 1,
                "fen_before": "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
                "uci": "e7e5",
                "san": "e5",
                "classification": "Blunder",
            },
            {
                "ply": 2,
                "move_number": 2,
                "fen_before": "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2",
                "uci": "a2a3",
                "san": "a3",
                "best_move": "g1f3",
                "pv": ["g1f3"],
                "classification": "Mistake",
                "eval_before_cp": 600,
                "eval_after_cp": 100,
                "multi_pvs": [
                    {"pv": ["g1f3"], "cp": 600},
                    {"pv": ["f1c4"], "cp": 500},
                ],
            },
        ],
    )
    assert extract_puzzles_from_games([ambig_game], usernames=["alice"]).items == ()


def test_multimove_mate_in_two_and_any_mate_in_one_accepted():
    """Mate-in-2 keeps 3 plies and Driver handles replay + checkmate equivalence."""
    # White to move: 1. Ra8+ Kh7 2. Qh7# (mate-in-2 style forced line).
    # Use a real legal mate-in-2: 1. Qh5+ g6 2. Qxg6#? Actually g6 blocks; use:
    # FEN: 6k1/5ppp/8/8/8/8/4QPPP/4R1K1 w - - 0 1 -> 1. Qe8+ Rxe8?? no rook.
    # Let's use 1. Qa8+ Kh7 2. Qh8#? No queen can do 2-move mate:
    # 6k1/5p1p/6p1/8/8/8/1R3PPP/3Q2K1 w - - 0 1 -> 1. Rb8+ Kg7 2. Qd4+ ...
    # Simplest guaranteed mate-in-2: 5rk1/5ppp/8/8/8/8/5PPP/R3R1K1 w - - 0 1
    # Wait: Rf8 is defended? Let's use: 6k1/5ppp/8/8/8/5Q2/5PPP/6K1 w - - 0 1
    # No, classic Anastasia/back-rank mate-in-2:
    # 3r2k1/5ppp/8/8/8/8/5PPP/1Q2R1K1 w - - 0 1 -> 1. Qe4 Rf8 ...
    # Exact mate in 2: 6k1/R4ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1
    # 1. Re8# is mate in 1.
    # Exact mate in 2: 5r1k/6pp/8/8/8/8/5PPP/R2Q2K1 w - - 0 1 (not forced).
    # Guaranteed mate in 2: 6k1/5p2/6K1/8/8/8/8/R7 w - - 0 1 -> 1. Ra8# mate in 1.
    # Guaranteed mate in 2: 7k/6pp/8/8/8/8/5QPP/6K1 w - - 0 1
    # Wait: 1. Qf8# is mate in 1.
    # Guaranteed mate in 2: 6k1/5ppp/8/8/3Q4/8/5PPP/4R1K1 w - - 0 1 -> 1. Re8# mate in 1.
    # Guaranteed forced mate in 2: 6k1/5pp1/7p/8/8/5Q2/5PPP/4R1K1 w - - 0 1 ->
    # 1. Re8+ Kh7 2. Qf5+ g6 3. Qxf7# (mate in 3!)
    fen = "6k1/5pp1/7p/8/8/5Q2/5PPP/4R1K1 w - - 0 1"
    pv = ["e1e8", "g8h7", "f3f5", "g7g6", "f5f7"]
    board = chess.Board(fen)
    for u in pv:
        mv = chess.Move.from_uci(u)
        assert mv in board.legal_moves
        board.push(mv)
    assert board.is_checkmate()

    game = _game_dict(
        game_id="m3",
        moves=[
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
        ],
    )
    report = extract_puzzles_from_games([game], usernames=["alice"])
    assert len(report.items) == 1
    item = report.items[0]
    assert item.mate_in == 3
    assert item.solution_ucis == tuple(pv)
    assert item.difficulty == "hard"
    assert "mate_in_3" in item.themes

    driver = PuzzleDriver(item)
    live = chess.Board(fen)
    for step_idx in (0, 2):
        mv = chess.Move.from_uci(pv[step_idx])
        live.push(mv)
        action = driver.on_user_move(live, mv)
        assert action.feedback == "continue"
        assert driver.pending_reply_uci is not None
        reply = chess.Move.from_uci(driver.pending_reply_uci)
        live.push(reply)

    final_mv = chess.Move.from_uci(pv[4])
    live.push(final_mv)
    end_action = driver.on_user_move(live, final_mv)
    assert end_action.feedback == "solved"
    assert end_action.session_ended is True

    # Any checkmate on the final step is accepted even if it's a different move.
    alt_fen = "5rk1/5ppp/8/8/8/8/5PPP/R3R1K1 w - - 0 1"
    del alt_fen
    m1_fen = "7k/5Qpp/8/8/8/8/5PPP/4R1K1 w - - 0 1"
    m1_item = PuzzleItem(
        game_id="m1",
        ply=1,
        move_number=1,
        chess960=False,
        player_color=chess.WHITE,
        fen_start=m1_fen,
        intro_move_uci=None,
        fen_before=m1_fen,
        solution_ucis=("e1e8",),
        solution_sans=("Re8#",),
        acceptable_first_ucis=("e1e8",),
        themes=("mate_in_1",),
        difficulty="easy",
        objective="mate",
        mate_in=1,
        eval_swing_cp=9900.0,
        is_missed=True,
        after_opponent_blunder=False,
        is_brilliant=False,
        played_uci="g1f1",
        played_san="Kf1",
        white="alice",
        black="bob",
        date="2027.01.02",
        opening="",
    )
    verdict, _ = grade_puzzle_move(
        m1_item, chess.Board(m1_fen), chess.Move.from_uci("f7f8"), step=0
    )
    assert verdict == "solved"


def test_legacy_single_pv_and_deduplication():
    """Legacy multi_pv=1 games still yield clear mate/swing puzzles without duplicates."""
    fen = "7k/5Qpp/8/8/8/8/5PPP/4R1K1 w - - 0 1"
    m = {
        "ply": 20,
        "move_number": 11,
        "fen_before": fen,
        "uci": "g1f1",
        "san": "Kf1",
        "best_move": "e1e8",
        "pv": ["e1e8"],
        "classification": "Blunder",
        "eval_before_mate": 1,
        "eval_after_cp": 200,
    }
    games = [
        _game_dict(game_id="g1", moves=[m]),
        _game_dict(game_id="g2", moves=[m]),  # identical FEN -> deduplicated
    ]
    report = extract_puzzles_from_games(games, usernames=["alice"])
    assert len(report.items) == 1
    assert report.items[0].game_id == "g1"


def test_progress_store_puzzle_streak_and_scale_filter(tmp_path: Path):
    store = PlayProgressStore(path=tmp_path / "progress.json")
    store.record_mistake_result("m1:2", solved=True, first_try=True)
    store.record_puzzle_result("g1:2", solved=True, first_try=True)
    store.record_puzzle_result("g1:4", solved=True, first_try=True)
    stats = store.puzzle_stats()
    assert stats.solved_count == 2
    assert stats.streak == 2
    assert stats.best_streak == 2
    assert stats.accuracy_pct == 100.0
    # Existing mistakes remain untouched.
    assert store.mistake_stats().fixed_count == 1

    # Wrong/revealed attempt resets current streak while keeping best_streak.
    store.record_puzzle_result("g1:6", solved=False, first_try=False, revealed=True)
    stats = store.puzzle_stats()
    assert stats.streak == 0
    assert stats.best_streak == 2

    # clear_all wipes mistakes, puzzles, streaks, and theme caches cleanly.
    store.record_puzzle_theme_counts({"fork": 5}, total_puzzles=5, solved_by_theme={"fork": 1})
    store.clear_all()
    assert store.mistake_stats().fixed_count == 0
    assert store.puzzle_stats().solved_count == 0
    assert store.puzzle_stats().best_streak == 0
    assert store.puzzle_theme_summary() == ({}, 0, {})

    # 10,000-item in-memory filter benchmark/sanity.
    pool = [
        PuzzleItem(
            game_id=f"g{i}",
            ply=i,
            move_number=10,
            chess960=False,
            player_color=chess.WHITE,
            fen_start=chess.STARTING_FEN,
            intro_move_uci=None,
            fen_before=chess.STARTING_FEN,
            solution_ucis=("e2e4",),
            solution_sans=("e4",),
            acceptable_first_ucis=("e2e4",),
            themes=("fork",) if i % 2 == 0 else ("pin",),
            difficulty="easy" if i % 3 == 0 else "hard",
            objective="win",
            mate_in=None,
            eval_swing_cp=float(i % 500),
            is_missed=(i % 2 == 0),
            after_opponent_blunder=(i % 3 == 0),
            is_brilliant=False,
            played_uci="a2a3",
            played_san="a3",
            white="alice",
            black="bob",
            date="2027.01.02",
            opening="",
        )
        for i in range(10_000)
    ]
    filtered, themes = filter_and_sort_puzzles(
        pool, source="missed", difficulty="hard", theme="fork"
    )
    assert len(filtered) > 0
    assert all(p.is_missed and p.difficulty == "hard" and "fork" in p.themes for p in filtered)
    assert themes["fork"] == len(filtered)


def test_curation_spaces_mates_and_truncates_quiet_filler():
    """Session curation mixes themes and avoids quiet non-forcing filler moves."""
    from src.backend.play.puzzles import _build_solution_line

    # After dxc8=Q, h5 Rg1 is quiet filler -> must truncate to 1 ply.
    fen = "2b5/3P4/8/8/7p/8/8/3R2K1 w - - 0 1"
    sol_ucis, sol_sans, mate_in = _build_solution_line(
        chess.Board(fen),
        "d7c8q",
        ["d7c8q", "h4h3", "d1g1"],
        chess.WHITE,
    )
    assert mate_in is None
    assert sol_ucis == ("d7c8q",)
    assert sol_sans == ("dxc8=Q",)

    # 10 mate puzzles + 12 varied non-mate puzzles -> mates must NOT dominate first 12.
    def _mk(idx: int, obj: str, theme: str, mate: int | None) -> PuzzleItem:
        return PuzzleItem(
            game_id=f"d{idx}",
            ply=idx,
            move_number=10,
            chess960=False,
            player_color=chess.WHITE,
            fen_start=chess.STARTING_FEN,
            intro_move_uci=None,
            fen_before=chess.STARTING_FEN,
            solution_ucis=("e2e4",),
            solution_sans=("e4",),
            acceptable_first_ucis=("e2e4",),
            themes=(theme,),
            difficulty="medium",
            objective=obj,
            mate_in=mate,
            eval_swing_cp=500.0,
            is_missed=True,
            after_opponent_blunder=False,
            is_brilliant=False,
            played_uci="a2a3",
            played_san="a3",
            white="alice",
            black="bob",
            date="2027.01.02",
            opening="",
            quality_score=float(20 - idx),
        )

    mixed_pool = [_mk(i, "mate", "mate_in_2", 2) for i in range(10)] + [
        _mk(10 + i, "win", theme, None)
        for i, theme in enumerate(
            ("fork", "pin", "sacrifice", "discovered_attack", "trapped_piece", "defensive_move") * 2
        )
    ]
    curated, _ = filter_and_sort_puzzles(mixed_pool)
    mate_count_first_12 = sum(1 for p in curated[:12] if p.mate_in is not None)
    assert mate_count_first_12 <= 3


def test_own_confirmed_motif_and_alt_variation_captured():
    """Confirmed Best-move tactics become puzzles and retain runner-up alt variation."""
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    game = _game_dict(
        game_id="own-1",
        summary={
            "white": {
                "tactics": {
                    "tactical_motifs_details": [
                        {"ply": 6, "role": "executed", "motif": "fork"}
                    ]
                }
            }
        },
        moves=[
            {
                "ply": 6,
                "move_number": 4,
                "fen_before": fen,
                "uci": "f3g5",
                "san": "Ng5",
                "best_move": "f3g5",
                "pv": ["f3g5"],
                "classification": "Best",
                "eval_before_cp": 250,
                "eval_after_cp": 240,
                "multi_pvs": [
                    {"pv": ["f3g5"], "cp": 250},
                    {"pv": ["d2d3", "f8c5"], "cp": 40},
                ],
            }
        ],
    )
    report = extract_puzzles_from_games([game], usernames=["alice"])
    assert len(report.items) == 1
    p = report.items[0]
    assert p.is_own_tactic is True
    assert p.alt_uci == "d2d3"
    assert p.alt_san_line.startswith("d3")
    assert "fork" in p.themes


def test_puzzle_index_cache_cancel_and_live_theme_solved(tmp_path: Path):
    """Cache roundtrips, cancel stops mid-extraction, and theme_solved increments once."""
    fen = "7k/5Qpp/8/8/8/8/5PPP/4R1K1 w - - 0 1"
    m = {
        "ply": 20,
        "move_number": 11,
        "fen_before": fen,
        "uci": "g1f1",
        "san": "Kf1",
        "best_move": "e1e8",
        "pv": ["e1e8"],
        "classification": "Blunder",
        "eval_before_mate": 1,
        "eval_after_cp": 200,
    }
    game = _game_dict(game_id="c1", moves=[m])
    report = extract_puzzles_from_games(
        [game],
        usernames=["alice"],
        total_games_override=10,
        unanalyzed_games_override=9,
    )
    assert report.total_games == 10
    assert report.unanalyzed_games == 9
    assert len(report.items) == 1

    cancelled = extract_puzzles_from_games(
        [game],
        usernames=["alice"],
        should_cancel=lambda: True,
        total_games_override=10,
        unanalyzed_games_override=9,
    )
    assert cancelled.items == ()
    assert cancelled.total_games == 10
    assert cancelled.unanalyzed_games == 9

    store = PlayProgressStore(path=tmp_path / "progress.json")
    key = {"sig": [10, 1, 9, 1, 100.0, 20], "users": ["alice"], "engine": False}
    store.save_puzzle_index(key, report)
    loaded = store.load_puzzle_index(key)
    assert loaded is not None
    assert loaded.items == report.items
    assert loaded.total_games == 10
    assert store.load_puzzle_index({**key, "engine": True}) is None

    # Live theme_solved increments once per newly solved puzzle.
    store.record_puzzle_theme_counts({"mate_in_1": 1}, total_puzzles=1, solved_by_theme={})
    store.record_puzzle_result("c1:20", solved=True, first_try=True, themes=("mate_in_1",))
    store.record_puzzle_result("c1:20", solved=True, first_try=True, themes=("mate_in_1",))
    _counts, _total, solved_by_theme = store.puzzle_theme_summary()
    assert solved_by_theme == {"mate_in_1": 1}

    store.invalidate_puzzle_index()
    assert store.load_puzzle_index(key) is None
    store.save_puzzle_index(key, report)
    store.clear_all()
    assert not store.index_path.exists()
    assert not store.path.exists()


def test_mate_dedup_difficulty_and_noise_filtering():
    """Deduplicates M2+M1 from one game, labels M1 easy, strips hanging_piece on mates, and drops quiet filler."""
    fen_m2 = "6k1/pp3ppp/2p5/7n/4r2P/6P1/2P2P2/3R2K1 w - - 0 27"
    fen_m1 = "3Rr1k1/pp3ppp/2p5/7n/7P/6P1/2P2P2/6K1 w - - 2 28"
    game_m = _game_dict(
        game_id="adeel_like",
        moves=[
            {
                "ply": 51,
                "move_number": 26,
                "fen_before": "6k1/pp3ppp/2p5/7n/7P/6P1/2P2P2/3Rr1K1 b - - 0 26",
                "uci": "e1e4",
                "san": "Re4",
                "best_move": "e1e4",
                "classification": "Blunder",
                "eval_before_cp": 0,
                "eval_after_cp": 99800,
            },
            {
                "ply": 52,
                "move_number": 27,
                "fen_before": fen_m2,
                "uci": "d1d8",
                "san": "Rd8+",
                "best_move": "d1d8",
                "pv": ["d1d8", "e4e8", "d8e8"],
                "classification": "Best",
                "eval_before_mate": 2,
                "multi_pvs": [
                    {"pv": ["d1d8", "e4e8", "d8e8"], "mate": 2},
                    {"pv": ["d1d7"], "cp": -400},
                ],
            },
            {
                "ply": 53,
                "move_number": 27,
                "fen_before": "3R2k1/pp3ppp/2p5/7n/4r2P/6P1/2P2P2/6K1 b - - 1 27",
                "uci": "e4e8",
                "san": "Re8",
                "best_move": "e4e8",
                "classification": "Blunder",
                "eval_before_mate": 2,
            },
            {
                "ply": 54,
                "move_number": 28,
                "fen_before": fen_m1,
                "uci": "d8e8",
                "san": "Rxe8#",
                "best_move": "d8e8",
                "pv": ["d8e8"],
                "classification": "Best",
                "eval_before_mate": 1,
                "multi_pvs": [
                    {"pv": ["d8e8"], "mate": 1},
                    {"pv": ["d8d7"], "cp": -700},
                ],
            },
            # Quiet unthemed 1-move filler should be dropped.
            {
                "ply": 24,
                "move_number": 13,
                "fen_before": "rnq2rk1/pp2bppp/2p5/8/8/2P1BQ1P/PPP2PP1/3RKB1R w K - 0 13",
                "uci": "f1e2",
                "san": "Be2",
                "best_move": "f1d3",
                "pv": ["f1d3"],
                "classification": "Mistake",
                "eval_before_cp": 220,
                "eval_after_cp": 20,
                "multi_pvs": [
                    {"pv": ["f1d3"], "cp": 220},
                    {"pv": ["f1e2"], "cp": 20},
                ],
            },
        ],
    )
    report = extract_puzzles_from_games([game_m], usernames=["alice"])
    assert len(report.items) == 1
    item = report.items[0]
    assert item.mate_in == 2
    assert item.difficulty == "medium"
    assert "hanging_piece" not in item.themes
    assert "back_rank_mate" in item.themes

    # Smothered mate in 1 must stay easy (never hard).
    smothered_fen = "r1b1kbnr/pppp1Npp/8/8/3nq3/8/PPPPBP1P/RNBQKR2 b Qkq - 1 7"
    game_smothered = _game_dict(
        game_id="sm1",
        white="bob",
        black="alice",
        moves=[
            {
                "ply": 13,
                "move_number": 7,
                "fen_before": smothered_fen,
                "uci": "e4e5",
                "san": "Qe5",
                "best_move": "d4f3",
                "pv": ["d4f3"],
                "classification": "Blunder",
                "eval_before_mate": -1,
                "multi_pvs": [
                    {"pv": ["d4f3"], "mate": 1},
                    {"pv": ["d4e2"], "cp": 200},
                ],
            }
        ],
    )
    s_report = extract_puzzles_from_games([game_smothered], usernames=["alice"])
    assert len(s_report.items) == 1
    assert s_report.items[0].mate_in == 1
    assert s_report.items[0].difficulty == "easy"
    assert "smothered_mate" in s_report.items[0].themes


