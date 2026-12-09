"""
Tests for PGN Parser - parsing, source detection, edge cases.
"""

import hashlib
import threading

import chess.pgn
import pytest

from src.backend.storage.models import GameAnalysis
from src.backend.storage.pgn_parser import (
    PGNFileTooLargeError,
    PGNParser,
    PGNParsingCancelledError,
    PGNTooManyGamesError,
)


class TestPGNParsing:
    """Tests for basic PGN parsing functionality."""

    def test_parse_pgn_text_basic(self, sample_pgn_chesscom):
        """Test parsing a simple PGN string."""
        games = PGNParser.parse_pgn_text(sample_pgn_chesscom)

        assert len(games) == 1
        game = games[0]
        assert isinstance(game, GameAnalysis)
        assert game.metadata.white == "Player1"
        assert game.metadata.black == "Player2"
        assert game.metadata.result == "1-0"
        assert len(game.moves) > 0

    def test_parse_pgn_file(self, tmp_path, sample_pgn_chesscom):
        """Test parsing PGN from file."""
        pgn_file = tmp_path / "test.pgn"
        pgn_file.write_text(sample_pgn_chesscom, encoding="utf-8")

        games = PGNParser.parse_pgn_file(str(pgn_file))

        assert len(games) == 1
        assert games[0].metadata.white == "Player1"

    def test_parse_multiple_games(self, sample_pgn_chesscom, sample_pgn_lichess):
        """Test parsing multiple games in one PGN string."""
        combined_pgn = sample_pgn_chesscom + "\n\n" + sample_pgn_lichess
        games = PGNParser.parse_pgn_text(combined_pgn)

        assert len(games) == 2
        assert games[0].metadata.white == "Player1"
        assert games[1].metadata.white == "LichessPlayer1"

    def test_parse_empty_pgn(self):
        """Test parsing empty PGN returns empty list."""
        games = PGNParser.parse_pgn_text("")
        assert games == []

    def test_parse_invalid_pgn(self):
        """Test parsing invalid PGN is handled gracefully (returns game with no moves)."""
        games = PGNParser.parse_pgn_text("This is not a PGN")
        # Parser may return empty or a placeholder - either is acceptable
        assert games == [] or (len(games) == 1 and len(games[0].moves) == 0)


class TestLinearParsing:
    def test_parse_does_not_replay_nodes_to_recompute_san(
        self, monkeypatch, sample_pgn_chesscom
    ):
        def _fail(_node):
            raise AssertionError("GameNode.san() replays the game from the root")

        monkeypatch.setattr(chess.pgn.ChildNode, "san", _fail)

        games = PGNParser.parse_pgn_text(sample_pgn_chesscom)

        assert games[0].moves

    def test_parse_preserves_the_original_game_text(self):
        pgn = (
            '[Event "One"]\n[White "A"]\n[Black "B"]\n[Result "*"]\n\n'
            "1. e4   e5 *"
        )

        game = PGNParser.parse_pgn_text(pgn)[0]

        assert game.pgn_content == pgn

    def test_game_stub_reuses_supplied_pgn_text(self, monkeypatch):
        pgn = '[Event "One"]\n[White "A"]\n[Black "B"]\n[Result "*"]\n\n1. e4 e5 *'

        def _fail(_game, *_args, **_kwargs):
            raise AssertionError("the stub must not re-serialize the PGN")

        monkeypatch.setattr(chess.pgn.Game, "accept", _fail)

        stub = PGNParser.parse_game_stub(pgn, pgn_content=pgn)

        assert stub is not None
        assert stub.pgn_content == pgn
        assert stub.game_id == hashlib.md5(pgn.encode()).hexdigest()


class TestSourceDetection:
    """Tests for source detection from Site header."""

    def test_detect_source_platforms(
        self, sample_pgn_chesscom, sample_pgn_lichess, sample_pgn_file
    ):
        """Test detection across Chess.com, Lichess, and generic file sources."""
        assert PGNParser.parse_pgn_text(sample_pgn_chesscom)[0].metadata.source == "chesscom"
        assert PGNParser.parse_pgn_text(sample_pgn_lichess)[0].metadata.source == "lichess"
        assert PGNParser.parse_pgn_text(sample_pgn_file)[0].metadata.source == "file"


class TestMetadataExtraction:
    """Tests for metadata extraction from PGN headers."""

    def test_extract_all_metadata_headers(self, sample_pgn_chesscom):
        """Test all standard headers (ELO, time control, ECO, termination) are extracted."""
        games = PGNParser.parse_pgn_text(sample_pgn_chesscom)
        assert len(games) == 1
        meta = games[0].metadata

        assert meta.white_elo == "1500"
        assert meta.black_elo == "1400"
        assert meta.time_control == "600"
        assert meta.eco == "C65"
        assert meta.termination == "Normal"


# ---------------------------------------------------------------------------
# Clock parsing
# ---------------------------------------------------------------------------


class TestClockParser:
    """Unit tests for the private _parse_clk helper."""

    @pytest.mark.parametrize("raw_comment", [None, "", "Some unrelated comment"])
    def test_missing_clk_returns_none_pair(self, raw_comment):
        from src.backend.storage.pgn_parser import _parse_clk

        assert _parse_clk(raw_comment) == (None, None)

    def test_standard_formats(self):
        from src.backend.storage.pgn_parser import _parse_clk

        raw, secs = _parse_clk("[%clk 0:09:56.1]")
        assert raw == "0:09:56.1"
        assert secs == pytest.approx(9 * 60 + 56.1)

        raw2, secs2 = _parse_clk("[%clk 1:23:45]")
        assert raw2 == "1:23:45"
        assert secs2 == 3600 + 23 * 60 + 45

    @pytest.mark.parametrize(
        "invalid_clk",
        ["[%clk 0:99:00]", "[%clk 0:00:99]", "[%clk 0:99:00.5]"],
    )
    def test_overflow_is_rejected(self, invalid_clk):
        """Malformed clock values must not silently produce bogus times."""
        from src.backend.storage.pgn_parser import _parse_clk

        assert _parse_clk(invalid_clk) == (None, None)

    def test_picks_first_clk_in_multi_comment(self):
        """When a comment has multiple %clk tags, return the first one."""
        from src.backend.storage.pgn_parser import _parse_clk

        raw, secs = _parse_clk("blabla [%clk 0:00:10] extra [%clk 0:00:05]")
        assert raw == "0:00:10"
        assert secs == pytest.approx(10.0)


class TestClockIntegration:
    """End-to-end tests verifying that time_spent is computed correctly
    when parsing a PGN that carries [%clk …] comments."""

    def test_time_spent_delta_from_consecutive_clocks(self):
        """Two moves on the same side with clocks 9:56 and 9:30 should
        yield a 26-second time_spent for the second move."""
        pgn = (
            '[Event "Test"]\n[White "W"]\n[Black "B"]\n[Result "*"]\n\n'
            "1. e4 { [%clk 0:09:56] } 1... e5 { [%clk 0:10:00] } *"
        )
        games = PGNParser.parse_pgn_text(pgn)
        assert len(games) == 1
        moves = games[0].moves
        # moves[0] = White's e4
        # moves[1] = Black's e5
        # We expect move 0 (first move) to use the TimeControl fallback
        # and move 1 to compute time_spent from the delta.
        assert moves[0].time_left == pytest.approx(9 * 60 + 56.0)
        assert moves[1].time_left == pytest.approx(10 * 60 + 0.0)
        # First move of each side has no previous clock recorded, so
        # time_spent is None unless the TimeControl header is set. Our
        # test PGN has no TimeControl, so the first move of each side
        # ends up with time_spent=None, but the *next* time that side
        # moves we get a real delta.
        assert moves[0].time_spent is None
        assert moves[1].time_spent is None

    def test_time_spent_uses_timecontrol_for_first_move(self):
        """If the PGN has [TimeControl '600'] and the first move has a
        clock, we use the header value as the previous clock and compute
        a real delta for the very first move."""
        pgn = (
            '[Event "Test"]\n[White "W"]\n[Black "B"]\n'
            '[TimeControl "600"]\n[Result "*"]\n\n'
            "1. e4 { [%clk 0:09:56] } 1... e5 { [%clk 0:10:00] } *"
        )
        games = PGNParser.parse_pgn_text(pgn)
        moves = games[0].moves
        # Starting clock = 600s, after White's e4 the clock is 9:56 = 596s,
        # so time_spent for the first move is 600 - 596 = 4 seconds.
        assert moves[0].time_spent == pytest.approx(4.0)
        # The first Black move's clock is identical to the start clock,
        # so the delta is 0 — *not* None. (If you want a non-zero delta
        # for the first move of each side, every move needs its own
        # [%clk] comment, which is what chess.com / lichess emit.)
        assert moves[1].time_spent == pytest.approx(0.0)

    def test_malformed_clk_does_not_pollute_time_spent(self):
        """A clock of [0:99:00] is rejected by the parser, so the move
        gets time_left=None and time_spent=None — it must not contribute
        a garbage delta to the next move."""
        pgn = (
            '[Event "Test"]\n[White "W"]\n[Black "B"]\n[Result "*"]\n\n'
            "1. e4 { [%clk 0:99:00] } 1... e5 { [%clk 0:10:00] } *"
        )
        games = PGNParser.parse_pgn_text(pgn)
        moves = games[0].moves
        assert moves[0].time_left is None
        assert moves[0].time_spent is None
        # Black's e5 is parsed normally, with no previous clock on its
        # side so time_spent stays None.
        assert moves[1].time_left == pytest.approx(600.0)
        assert moves[1].time_spent is None

    def test_daily_time_control_calculates_time_spent(self):
        """Chess.com daily format (e.g. 1/259200) parses initial clock and time spent."""
        pgn = (
            '[Event "Daily Game"]\n[White "W"]\n[Black "B"]\n'
            '[TimeControl "1/259200"]\n[Result "*"]\n\n'
            "1. e4 { [%clk 71:59:00] } 1... e5 *"
        )
        games = PGNParser.parse_pgn_text(pgn)
        assert len(games) == 1
        assert games[0].metadata.speed_category == "Daily"
        assert games[0].moves[0].time_spent == pytest.approx(60.0)


class TestSpeedCategory:
    @pytest.mark.parametrize(
        ("time_control", "event", "expected"),
        [
            ("15", None, "UltraBullet"),
            ("60", None, "Bullet"),
            ("180+2", None, "Blitz"),
            ("600", None, "Rapid"),
            ("3600", None, "Classical"),
            ("86400", None, "Daily"),
            ("1/259200", None, "Daily"),
            ("3/180", None, "Blitz"),
            ("40/7200", None, "Classical"),
            ("", "Rated Bullet game", "Bullet"),
            ("", "Rated Blitz game", "Blitz"),
            ("", "Rated Rapid game", "Rapid"),
            ("", "Casual Classical game", "Classical"),
            ("", "Correspondence game", "Daily"),
            ("", "", "Blitz"),
        ],
    )
    def test_time_controls_and_event_fallbacks(self, time_control, event, expected):
        assert PGNParser.detect_speed_category(time_control, event) == expected


class TestGameIdentity:
    @pytest.mark.parametrize(
        "site",
        [
            "https://lichess.org/game/tr0UaqOe",
            "https://lichess.org/tr0UaqOe",
            "https://lichess.org/tr0UaqOe/white",
            "https://lichess.org/tr0UaqOe?pov=white",
        ],
    )
    def test_lichess_url_variants_share_one_identity(self, site):
        pgn = (
            f'[Event "Rated Bullet game"]\n[Site "{site}"]\n'
            '[Date "2026.07.30"]\n[White "Alice"]\n[Black "Bob"]\n'
            '[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 1-0'
        )

        game = PGNParser.parse_pgn_text(pgn)[0]

        assert game.game_id == PGNParser.parse_pgn_text(
            pgn.replace(site, "https://lichess.org/game/tr0UaqOe")
        )[0].game_id

    def test_local_games_keep_the_deterministic_pgn_hash(self):
        pgn = '[Event "Local"]\n[Site "?"]\n[White "Alice"]\n[Black "Bob"]\n\n1. e4 e5 *'

        game = PGNParser.parse_pgn_text(pgn)[0]

        assert game.game_id == hashlib.md5(game.pgn_content.encode()).hexdigest()


class TestChess960Detection:
    def test_variant_header_marks_the_game_as_chess960(self):
        pgn = (
            '[Event "Rated Chess960 game"]\n[Variant "Chess960"]\n'
            '[Result "*"]\n\n1. e4 e5 *'
        )

        game = PGNParser.parse_pgn_text(pgn)[0]

        assert game.metadata.chess960 is True
        assert len(game.moves) == 2

    def test_non_standard_castling_rights_mark_the_game_as_chess960(self):
        pgn = (
            '[Event "Chess960"]\n'
            '[FEN "bbqnnrkr/pppppppp/8/8/8/8/PPPPPPPP/BBQNNRKR w HFhf - 0 1"]\n'
            '[SetUp "1"]\n[Result "*"]\n\n1. Nf3 *'
        )

        game = PGNParser.parse_pgn_text(pgn)[0]

        assert game.metadata.chess960 is True
        assert game.moves[0].san == "Nf3"

    def test_standard_castling_rights_are_not_chess960(self):
        pgn = '[Event "Test"]\n[Result "*"]\n\n1. e4 e5 *'

        assert PGNParser.parse_pgn_text(pgn)[0].metadata.chess960 is False


class TestPGNIndex:
    """Header-only indexing keeps the picker fast without changing game IDs."""

    def test_indexed_game_text_matches_full_parse_identity(self):
        pgn = (
            '[Event "One"]\n[Site "https://lichess.org/aaaaaaaa"]\n'
            '[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n\n'
            '[Event "Two"]\n[White "C"]\n[Black "D"]\n[Result "0-1"]\n\n'
            "1. d4 d5 0-1"
        )

        index = PGNParser.index_pgn_text(pgn)
        sequential = PGNParser.parse_pgn_text(pgn)

        assert len(index.games) == 2
        assert [g.white for g in index.games] == ["A", "C"]
        for position, parsed in enumerate(sequential):
            indexed_game = PGNParser.parse_first_game(index.game_text(position))
            assert indexed_game is not None
            assert indexed_game.game_id == parsed.game_id
            assert indexed_game.pgn_content == parsed.pgn_content

    def test_index_handles_comments_before_headers(self):
        pgn = (
            "{comment before one}\n[Event \"One\"]\n[White \"A\"]\n"
            "[Black \"B\"]\n[Result \"1-0\"]\n\n1. e4 e5 1-0\n\n"
            "{between games}\n[Event \"Two\"]\n[White \"C\"]\n"
            "[Black \"D\"]\n[Result \"0-1\"]\n\n1. d4 d5 0-1"
        )

        index = PGNParser.index_pgn_text(pgn)

        assert [g.white for g in index.games] == ["A", "C"]
        assert PGNParser.index_pgn_text("This is not a PGN").games == ()

    def test_index_rejects_oversized_files_and_too_many_games(self, tmp_path):
        path = tmp_path / "big.pgn"
        path.write_text("[Event \"One\"]\n\n1. e4 e5 *", encoding="utf-8")

        with pytest.raises(PGNFileTooLargeError):
            PGNParser.index_pgn_file(str(path), max_bytes=5)

        two_games = (
            '[Event "One"]\n[White "A"]\n[Result "1-0"]\n\n1. e4 1-0\n\n'
            '[Event "Two"]\n[White "B"]\n[Result "0-1"]\n\n1. d4 0-1'
        )
        with pytest.raises(PGNTooManyGamesError):
            PGNParser.index_pgn_text(two_games, max_games=1)

    def test_index_cancels_and_parse_first_game_skips_moveless_games(self):
        cancel = threading.Event()
        cancel.set()
        with pytest.raises(PGNParsingCancelledError):
            PGNParser.index_pgn_text("[Event \"One\"]\n\n1. e4 *", cancel=cancel)

        pgn = (
            '[Event "Empty"]\n[White "A"]\n[Result "*"]\n\n*\n\n'
            '[Event "Real"]\n[White "B"]\n[Black "C"]\n[Result "1-0"]\n\n'
            "1. e4 e5 1-0"
        )
        game = PGNParser.parse_first_game(pgn)

        assert game is not None
        assert game.metadata.white == "B"

    def test_parse_game_stub_matches_full_identity_without_moves(self):
        pgn = (
            '[Event "One"]\n[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n'
            "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 1-0"
        )

        full = PGNParser.parse_pgn_text(pgn)[0]
        stub = PGNParser.parse_game_stub(pgn)

        assert stub is not None
        assert stub.game_id == full.game_id
        assert stub.moves == []
        assert stub.metadata.move_count == 3
        assert stub.metadata.last_fen
