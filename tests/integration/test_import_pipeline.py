# SPDX-License-Identifier: GPL-3.0-only
"""PGN candidates flow through the bulk worker into real history storage."""

from __future__ import annotations

from src.backend.storage.game_history import GameHistoryManager
from src.workers.imports.game_import_worker import BulkGameImportWorker
from tests.support.data import load_pgn
from tests.support.factories import make_candidate


def test_selected_pgn_candidates_are_persisted_as_unanalyzed_games(
    qapp, tmp_path
):
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    candidates = [
        make_candidate(candidate_id=1, pgn=load_pgn("chesscom")),
        make_candidate(candidate_id=2, pgn=load_pgn("lichess")),
    ]
    worker = BulkGameImportWorker(candidates, manager)
    completed = []
    worker.completed.connect(lambda inserted, skipped: completed.append((inserted, skipped)))

    worker.run()

    assert completed == [(2, 0)]
    rows = manager.get_all_games()
    assert {row["white"] for row in rows} == {"Player1", "LichessPlayer1"}
    assert all(row["analysis_status"] == "not_started" for row in rows)
    manager.close()
