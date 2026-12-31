# SPDX-License-Identifier: GPL-3.0-only
"""Tests for async CSV export and tag round-trip through CSV import."""

from __future__ import annotations

from unittest.mock import patch

from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.pgn_parser import PGNParser
from src.workers.history.csv_export_worker import CsvExportWorker
from src.workers.history.csv_import_worker import CsvImportWorker


def test_csv_export_and_import_round_trip_preserves_tags(tmp_path, qapp):
    src_db = str(tmp_path / "src.db")
    dst_db = str(tmp_path / "dst.db")
    csv_path = tmp_path / "games.csv"

    src = GameHistoryManager(src_db)
    pgn = (
        '[Event "RoundTrip"]\n[Site "?"]\n[Date "2026.01.01"]\n'
        '[White "Alice"]\n[Black "Bob"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n'
    )
    stub = PGNParser.parse_game_stub(pgn, pgn_content=pgn)
    src.save_unanalyzed_games_bulk([stub])
    src.set_game_tags(stub.game_id, ["opening", "sharp line"])

    exported = []
    worker = CsvExportWorker(src, str(csv_path))
    worker.exported.connect(exported.append)
    worker.run()

    assert exported == [1]
    assert csv_path.exists()
    assert list(tmp_path.glob("*.tmp")) == []

    dst = GameHistoryManager(dst_db)
    imported = []
    imp = CsvImportWorker(dst, str(csv_path))
    imp.imported.connect(lambda ins, sk: imported.append((ins, sk)))
    imp.run()

    assert imported == [(1, 0)]
    saved = dst.get_game(stub.game_id)
    assert saved is not None
    assert set(saved["tags"]) == {"opening", "sharp line"}


def test_csv_export_cleans_temp_file_on_failure(tmp_path, qapp):
    db_path = str(tmp_path / "fail.db")
    csv_path = tmp_path / "games.csv"
    hm = GameHistoryManager(db_path)
    pgn = '[Event "E"]\n[White "A"]\n[Black "B"]\n[Result "1-0"]\n\n1. e4 e5 1-0\n'
    stub = PGNParser.parse_game_stub(pgn, pgn_content=pgn)
    hm.save_unanalyzed_games_bulk([stub])

    errors = []
    worker = CsvExportWorker(hm, str(csv_path))
    worker.error.connect(errors.append)
    with patch("src.workers.history.csv_export_worker.os.replace", side_effect=OSError("disk full")):
        worker.run()

    assert len(errors) == 1
    assert not csv_path.exists()
    assert list(tmp_path.glob("*.tmp")) == []
