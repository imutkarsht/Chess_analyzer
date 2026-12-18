"""Normalized identity keys used for 'already in history' badges."""

from src.backend.models.import_candidates import GameBatch
from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.game_identity import (
    game_content_identity,
    game_identity_key,
    normalize_date,
)
from src.backend.storage.pgn_parser import PGNParser


def test_identity_key_normalizes_dates_and_player_names():
    assert normalize_date("2024-05-06") == "2024.05.06"
    assert normalize_date("2024/05/06") == "2024.05.06"
    assert game_identity_key(
        "2024-05-06", " Alice ", "BOB", "1-0"
    ) == ("2024.05.06", "alice", "bob", "1-0")


def test_history_returns_normalized_identity_keys(tmp_path):
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    pgn = (
        '[Event "One"]\n[Site "https://lichess.org/aaaaaaaa"]\n'
        '[Date "2024.05.06"]\n[White "Alice"]\n[Black "Bob"]\n'
        '[Result "1-0"]\n\n1. e4 e5 1-0'
    )
    game = PGNParser.parse_pgn_text(pgn)[0]
    manager.save_game(game, game.pgn_content)

    keys = manager.get_game_identity_keys()

    assert ("2024.05.06", "alice", "bob", "1-0") in keys


def test_history_keys_match_pgn_header_variant_for_import_badge(tmp_path):
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    full_pgn = (
        '[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.10.04"]\n'
        '[White "UTchess2308"]\n[Black "j2feelthings2"]\n[Result "1-0"]\n'
        '[UTCDate "2026.10.04"]\n[EndTime "19:27:05"]\n\n'
        "1. e4 { [%clk 0:02:00.9] } 1... e5 { [%clk 0:02:00.1] } 1-0"
    )
    short_pgn = (
        '[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.10.05"]\n'
        '[White "UTchess2308"]\n[Black "j2feelthings2"]\n[Result "1-0"]\n'
        '[EndTime "19:27:05 GMT+0000"]\n\n'
        "1. e4 { [%clk 0:02:01.0] } 1... e5 { [%clk 0:02:00.0] } 1-0"
    )
    manager.save_games_bulk(
        [
            {
                "id": "full",
                "white": "UTchess2308",
                "black": "j2feelthings2",
                "result": "1-0",
                "date": "2026.10.04",
                "pgn": full_pgn,
            }
        ]
    )
    keys = manager.get_game_identity_keys()

    assert game_content_identity(
        "UTchess2308", "j2feelthings2", "1-0", short_pgn
    ) in keys
    batch = GameBatch.from_pgn_index(
        PGNParser.index_pgn_text(short_pgn), keys, "variant.pgn"
    )
    assert batch.candidates[0].in_history is True
