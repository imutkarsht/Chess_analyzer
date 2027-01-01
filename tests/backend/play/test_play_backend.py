# SPDX-License-Identifier: GPL-3.0-only
"""Unit tests for the Qt-free Play & Learn backend domain package."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import chess
import pytest

from src.backend.play import (
    MAX_ONGOING_SESSIONS,
    ClockConfig,
    EngineMatchDriver,
    GameSetup,
    OngoingGameSnapshot,
    OngoingSessionStore,
    PlaySession,
    PositionSource,
    clear_board,
    preset_by_id,
    profile_for_elo,
    set_piece_at,
    uci_options_for,
    validate_fen,
    validate_position,
)


class TestStrengthCalibration:
    def test_dynamic_uci_elo_bounds_are_respected(self):
        options = {
            "UCI_LimitStrength": SimpleNamespace(type="check"),
            "UCI_Elo": SimpleNamespace(type="spin", min=1350, max=2850),
            "Skill Level": SimpleNamespace(type="spin", min=0, max=20),
        }
        # Above floor -> UCI_LimitStrength + clamped UCI_Elo
        opts, depth = uci_options_for(profile_for_elo(1800), options)
        assert opts == {"UCI_LimitStrength": True, "UCI_Elo": 1800}
        assert depth is None

        # Above engine max -> clamped to 2850
        opts, _ = uci_options_for(profile_for_elo(3000), options)
        assert opts == {"UCI_LimitStrength": True, "UCI_Elo": 2850}

        # Below engine floor (1350) -> Skill Level + depth cap fallback
        opts, depth = uci_options_for(profile_for_elo(1320), options)
        assert opts["UCI_LimitStrength"] is False
        assert 0 <= opts["Skill Level"] <= 6
        assert depth is not None

    def test_engine_without_uci_limit_strength_falls_back_to_skill_level(self):
        options = {"Skill Level": SimpleNamespace(type="spin", min=0, max=20)}
        opts, depth = uci_options_for(profile_for_elo(900), options)
        assert "UCI_LimitStrength" not in opts
        assert "Skill Level" in opts
        assert depth == 2

    def test_full_strength_disables_limiter(self):
        options = {
            "UCI_LimitStrength": SimpleNamespace(type="check"),
            "UCI_Elo": SimpleNamespace(type="spin", min=1320, max=3190),
            "Skill Level": SimpleNamespace(type="spin", min=0, max=20),
        }
        opts, depth = uci_options_for(preset_by_id("max"), options)
        assert opts == {"UCI_LimitStrength": False, "Skill Level": 20}
        assert depth is None


class TestPositionEditor:
    def test_valid_starting_position(self):
        board, validation = validate_fen(chess.STARTING_FEN)
        assert board is not None
        assert validation.is_valid is True
        assert validation.errors == ()

    @pytest.mark.parametrize(
        ("fen", "expected_fragment"),
        [
            ("", "empty"),
            ("not a fen", "expected"),
            ("8/8/8/8/8/8/8/8 w - - 0 1", "White king"),
            ("4k3/8/8/8/8/8/8/P3K3 w - - 0 1", "Pawns cannot"),
            ("4k3/4Q3/8/8/8/8/8/4K3 w - - 0 1", "not to move"),
            ("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3", "checkmate"),
            ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", "stalemate"),
            ("4k3/8/8/8/8/8/8/4K3 w - - 0 1", "insufficient"),
        ],
    )
    def test_invalid_positions_explain_errors(self, fen, expected_fragment):
        _board, validation = validate_fen(fen)
        assert validation.is_valid is False
        assert any(expected_fragment.lower() in e.lower() for e in validation.errors)

    def test_set_piece_at_cleans_castling_rights(self):
        board = chess.Board()
        updated = set_piece_at(board, chess.H1, None)
        assert not updated.has_kingside_castling_rights(chess.WHITE)
        assert validate_position(updated).is_valid is True

    def test_clear_board_returns_empty_board(self):
        board = clear_board(chess960=True)
        assert board.chess960 is True
        assert len(board.piece_map()) == 0
        assert validate_position(board).is_valid is False


class TestPlaySessionAndDriver:
    def _new_session(self, *, player_color=chess.WHITE, starting_fen=chess.STARTING_FEN, chess960=False, allow_takebacks=True):
        driver = EngineMatchDriver(player_color=player_color, allow_takebacks=allow_takebacks)
        return PlaySession(starting_fen=starting_fen, chess960=chess960, driver=driver)

    def test_fools_mate_triggers_checkmate_and_pgn_export(self):
        session = self._new_session(player_color=chess.WHITE)
        assert session.submit_user_move(chess.Move.from_uci("f2f3")).request_engine_reply is True
        assert session.apply_engine_move("e7e5") is True
        assert session.submit_user_move(chess.Move.from_uci("g2g4")).request_engine_reply is True
        assert session.apply_engine_move("d8h4") is True

        status = session.status()
        assert status.is_active is False
        assert status.result == "0-1"
        assert status.termination == "checkmate"
        assert status.winner is chess.BLACK

        result = session.build_result(
            player_color=chess.WHITE,
            white_name="You",
            black_name="Stockfish 1500",
            opponent_label="Stockfish 1500",
            time_control="300+0",
        )
        assert result is not None
        assert '[Result "0-1"]' in result.pgn
        assert '[TimeControl "300+0"]' in result.pgn

    def test_takeback_pops_one_ply_when_busy_and_two_after_reply(self):
        session = self._new_session(player_color=chess.WHITE)
        session.submit_user_move(chess.Move.from_uci("e2e4"))
        assert session.takeback(engine_busy=True) == 1
        assert len(session.board.move_stack) == 0

        session.submit_user_move(chess.Move.from_uci("e2e4"))
        session.apply_engine_move("e7e5")
        assert session.takeback(engine_busy=False) == 2
        assert len(session.board.move_stack) == 0

    def test_threefold_repetition_auto_ends_as_draw(self):
        session = self._new_session(player_color=chess.WHITE)
        # Ng1-f3, Ng8-f6, Nf3-g1, Nf6-g8 repeated to reach threefold.
        for uci_pair in (
            ("g1f3", "g8f6"),
            ("f3g1", "f6g8"),
            ("g1f3", "g8f6"),
            ("f3g1", "f6g8"),
        ):
            session.submit_user_move(chess.Move.from_uci(uci_pair[0]))
            session.apply_engine_move(uci_pair[1])

        status = session.status()
        assert status.is_active is False
        assert status.result == "1/2-1/2"
        assert status.termination == "threefold_repetition"

    def test_pgn_includes_date_and_custom_opening_label(self):
        session = self._new_session(player_color=chess.WHITE)
        session.resign(chess.WHITE)
        result = session.build_result(
            player_color=chess.WHITE,
            white_name="You",
            black_name="Stockfish 1500",
            opponent_label="Stockfish 1500",
            opening="Custom Position",
        )
        assert result is not None
        assert "????.??.??" not in result.pgn
        assert '[Date "' in result.pgn
        assert '[Opening "Custom Position"]' in result.pgn

    def test_metrics_filter_respects_include_engine_games(self):
        from src.backend.analysis.metrics.filters import filter_games

        engine_game = {
            "white": "You",
            "black": "Stockfish 1500",
            "source": "chessAnalyzer",
            "analysis_status": "completed",
            "result": "1-0",
            "speed_category": "Blitz",
        }
        assert filter_games([engine_game], {"utchess2308"}) == []
        included = filter_games(
            [engine_game], {"utchess2308"}, include_engine_games=True
        )
        assert len(included) == 1
        assert included[0][1] == "white"
        # "Chess Analyzer" source filter matches engine games; "Chess.com" does not.
        assert (
            len(
                filter_games(
                    [engine_game],
                    {"utchess2308"},
                    source_filter="Chess Analyzer",
                    include_engine_games=True,
                )
            )
            == 1
        )
        assert (
            filter_games(
                [engine_game],
                {"utchess2308"},
                source_filter="Chess.com",
                include_engine_games=True,
            )
            == []
        )

    def test_timeout_with_insufficient_material_is_draw(self):
        # White King + pawn vs Black lone King: if White flags, Black cannot mate -> draw!
        fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
        session = self._new_session(starting_fen=fen)
        session.flag(chess.WHITE)
        assert session.status().result == "1/2-1/2"
        assert session.status().termination == "timeout_insufficient"

    def test_timeout_with_mating_material_awards_win(self):
        fen = "4k3/8/8/8/8/8/4Q3/4K3 w - - 0 1"
        session = self._new_session(starting_fen=fen)
        session.flag(chess.BLACK)
        assert session.status().result == "1-0"
        assert session.status().termination == "timeout"

    def test_chess960_pgn_includes_variant_and_fen_headers(self):
        # Classic Chess960 starting FEN (position 518)
        fen = chess.Board(chess960=True).fen()
        session = self._new_session(starting_fen=fen, chess960=True)
        session.resign(chess.WHITE)
        result = session.build_result(
            player_color=chess.WHITE,
            white_name="You",
            black_name="Stockfish",
            opponent_label="Stockfish",
        )
        assert result is not None
        assert '[Variant "Chess960"]' in result.pgn

    def test_draw_offer_acceptance_threshold(self):
        assert (
            EngineMatchDriver.should_accept_draw(
                ply_count=10, last_eval_cp=0, last_eval_mate=None, engine_color=chess.BLACK
            )
            is False
        )
        assert (
            EngineMatchDriver.should_accept_draw(
                ply_count=44, last_eval_cp=10, last_eval_mate=None, engine_color=chess.BLACK
            )
            is True
        )
        assert (
            EngineMatchDriver.should_accept_draw(
                ply_count=44, last_eval_cp=-200, last_eval_mate=None, engine_color=chess.BLACK
            )
            is False
        )


class TestOngoingSessionStore:
    def _make_snapshot(self, session_id: str, updated_at: float) -> OngoingGameSnapshot:
        return OngoingGameSnapshot(
            session_id=session_id,
            setup=GameSetup(
                starting_fen=chess.STARTING_FEN,
                player_color=chess.WHITE,
                strength=preset_by_id("club"),
                clock=ClockConfig(300, 0),
                source=PositionSource.INITIAL,
            ),
            resolved_player_color=chess.WHITE,
            moves_uci=("e2e4", "e7e5"),
            white_remaining_ms=295000,
            black_remaining_ms=298000,
            last_eval_cp=20,
            updated_at=updated_at,
        )

    def test_save_list_load_delete_and_cap(self, tmp_path):
        store = OngoingSessionStore(tmp_path / "active_play_sessions.json")
        for idx in range(MAX_ONGOING_SESSIONS + 3):
            store.save_snapshot(self._make_snapshot(f"s{idx}", updated_at=float(idx + 1)))

        summaries = store.list_summaries()
        assert len(summaries) == MAX_ONGOING_SESSIONS
        assert summaries[0].session_id == f"s{MAX_ONGOING_SESSIONS + 2}"

        loaded = store.load_snapshot(summaries[0].session_id)
        assert loaded is not None
        assert loaded.moves_uci == ("e2e4", "e7e5")

        store.delete_snapshot(summaries[0].session_id)
        assert store.load_snapshot(summaries[0].session_id) is None

    def test_corrupt_json_and_failed_write_are_safe(self, tmp_path):
        path = tmp_path / "active_play_sessions.json"
        path.write_text("{corrupt json", encoding="utf-8")
        store = OngoingSessionStore(path)
        assert store.list_summaries() == []

        with patch("src.backend.play.ongoing_store.os.replace", side_effect=OSError("disk full")):
            store.save_snapshot(self._make_snapshot("s1", updated_at=1.0))
        assert list(tmp_path.glob("*.tmp")) == []
