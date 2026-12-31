"""Bulk import storage behaviour."""

from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.pgn_parser import PGNParser

_PGN = (
    '[Event "One"]\n[Site "https://lichess.org/aaaaaaaa"]\n'
    '[Date "2024.05.06"]\n[White "Alice"]\n[Black "Bob"]\n'
    '[Result "1-0"]\n\n1. e4 e5 2. Nf3 Nc6 1-0'
)


def test_unanalyzed_bulk_history_uses_detector_termination(tmp_path):
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    pgn = (
        '[Event "rated bullet game"]\n'
        '[Site "https://lichess.org/game/rr4SgLCv"]\n'
        '[Date "2026.08.23"]\n[White "RipJaw016"]\n'
        '[Black "ImutKarsht"]\n[Result "1-0"]\n'
        '[TimeControl "120+1"]\n[Termination "Time forfeit"]\n\n'
        "1. e4 e5 2. Nf3 Nc6 1-0"
    )
    stub = PGNParser.parse_game_stub(pgn)
    assert stub is not None
    assert manager.save_unanalyzed_games_bulk([stub]) == (1, 0)

    stored = manager.get_game_analysis(stub.game_id)

    assert stored is not None
    assert stored.metadata.termination == "Time forfeit"
    assert stored.metadata.termination_description == "RipJaw016 won on time"


def test_save_game_rows_bulk_ignores_existing_without_lookups(tmp_path, monkeypatch):
    manager = GameHistoryManager(str(tmp_path / "rows.db"))
    row = {
        "id": "row-game",
        "white": "A",
        "black": "B",
        "result": "*",
        "pgn": "1. e4 e5 *",
    }

    def _fail(*_args, **_kwargs):
        raise AssertionError("bulk CSV rows must not check games one by one")

    monkeypatch.setattr(manager._games_repo, "get_game", _fail)

    assert manager.save_game_rows_bulk([row, dict(row)]) == 1
    assert manager.save_game_rows_bulk([row]) == 0
    assert manager.game_exists("row-game")


def test_save_unanalyzed_bulk_inserts_once_and_skips_existing(tmp_path):
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    stub = PGNParser.parse_game_stub(_PGN)
    assert stub is not None

    assert manager.save_unanalyzed_games_bulk([stub]) == (1, 0)
    assert manager.save_unanalyzed_games_bulk([stub]) == (0, 1)

    stored = manager.get_game_analysis(stub.game_id)
    assert stored is not None
    assert stored.metadata.move_count == 2
    assert stored.metadata.last_fen


_FULL_GAME_PGN = (
    '[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.10.04"]\n'
    '[Round "-"]\n[White "UTchess2308"]\n[Black "j2feelthings2"]\n'
    '[Result "1-0"]\n[UTCDate "2026.10.04"]\n[WhiteElo "1144"]\n'
    '[BlackElo "1125"]\n[TimeControl "120+1"]\n[EndTime "19:27:05"]\n'
    '[Link "https://www.chess.com/game/live/184820406034"]\n\n'
    "1. e4 { [%clk 0:02:00.9] } 1... e5 { [%clk 0:02:00.1] } 1-0"
)
_SHORT_GAME_PGN = (
    '[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.10.05"]\n'
    '[Round "-"]\n[White "UTchess2308"]\n[Black "j2feelthings2"]\n'
    '[Result "1-0"]\n[WhiteElo "1144"]\n[BlackElo "1125"]\n'
    '[TimeControl "120+1"]\n[EndTime "19:27:05 GMT+0000"]\n\n'
    "1. e4 { [%clk 0:02:01.0] } 1... e5 { [%clk 0:02:00.0] } 1-0"
)


def test_same_game_pgn_variants_never_create_duplicate_history_rows(tmp_path):
    import json

    manager = GameHistoryManager(str(tmp_path / "dedup.db"))
    manager.save_games_bulk(
        [
            {
                "id": "analyzed-id",
                "white": "UTchess2308",
                "black": "j2feelthings2",
                "result": "1-0",
                "date": "2026.10.04",
                "pgn": _FULL_GAME_PGN,
                "summary_json": json.dumps(
                    {"analysis_status": "completed", "analyzed_moves": 2}
                ),
                "timestamp": 100.0,
            }
        ]
    )
    manager.set_favorite("analyzed-id", True)
    manager.set_game_tags("analyzed-id", ["keep"])

    stub = PGNParser.parse_game_stub(_SHORT_GAME_PGN)
    assert stub is not None
    assert stub.game_id != "analyzed-id"
    assert manager.save_unanalyzed_games_bulk([stub]) == (0, 1)
    assert manager.save_games_bulk(
        [
            {
                "id": stub.game_id,
                "white": "UTchess2308",
                "black": "j2feelthings2",
                "result": "1-0",
                "date": "2026.10.05",
                "pgn": _SHORT_GAME_PGN,
                "summary_json": json.dumps(
                    {"analysis_status": "not_started", "analyzed_moves": 0}
                ),
            }
        ]
    ) == 0

    games = manager.get_all_games()
    assert [game["id"] for game in games] == ["analyzed-id"]
    assert json.loads(games[0]["summary_json"])["analysis_status"] == "completed"
    assert manager.get_game("analyzed-id")["is_favorite"] == 1
    assert manager.get_game("analyzed-id")["tags"] == ("keep",)


def test_startup_cleanup_merges_existing_duplicate_content(tmp_path):
    import json
    import sqlite3

    db_path = str(tmp_path / "existing-duplicates.db")
    manager = GameHistoryManager(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            "INSERT INTO games (id, white, black, result, date, pgn, "
            "summary_json, ai_summary, timestamp, is_favorite) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    "analyzed-id",
                    "UTchess2308",
                    "j2feelthings2",
                    "1-0",
                    "2026.10.04",
                    _FULL_GAME_PGN,
                    json.dumps({"analysis_status": "completed", "analyzed_moves": 2}),
                    None,
                    100.0,
                    1,
                ),
                (
                    "stub-id",
                    "UTchess2308",
                    "j2feelthings2",
                    "1-0",
                    "2026.10.05",
                    _SHORT_GAME_PGN,
                    json.dumps({"analysis_status": "not_started", "analyzed_moves": 0}),
                    None,
                    200.0,
                    0,
                ),
            ],
        )
    manager.set_game_tags("analyzed-id", ["keep"])
    manager.set_game_tags("stub-id", ["extra"])

    # Simulate a legacy database awaiting migration so startup dedup runs once.
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA user_version = 10")

    reopened = GameHistoryManager(db_path)

    assert [game["id"] for game in reopened.get_all_games()] == ["analyzed-id"]
    game = reopened.get_game("analyzed-id")
    assert json.loads(game["summary_json"])["analysis_status"] == "completed"
    assert game["is_favorite"] == 1
    assert game["tags"] == ("extra", "keep")
