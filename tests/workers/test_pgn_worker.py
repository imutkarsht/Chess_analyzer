# SPDX-License-Identifier: GPL-3.0-only
"""Background PGN indexing worker behaviour."""

from __future__ import annotations

import pytest

from src.backend.storage.pgn_parser import (
    PGNFileTooLargeError,
    PGNImportError,
    PGNParsingCancelledError,
    PGNTooManyGamesError,
)
from src.workers.imports import PgnIndexWorker
from tests.support.data import load_pgn


def test_worker_indexes_file_synchronously(qapp, tmp_path):
    path = tmp_path / "games.pgn"
    path.write_text(load_pgn("shortcut"), encoding="utf-8")

    worker = PgnIndexWorker(path=str(path))
    results = []
    worker.completed.connect(results.append)

    worker.run()

    assert len(results) == 1
    assert results[0].games[0].white == "W"


def test_worker_indexes_text(qapp):
    worker = PgnIndexWorker(text=load_pgn("chesscom"))
    results = []
    worker.completed.connect(results.append)

    worker.run()

    assert len(results) == 1
    assert results[0].games[0].white == "Player1"


def test_cancel_emits_cancelled(qapp, monkeypatch):
    monkeypatch.setattr(
        "src.workers.imports.pgn_worker.PGNParser.index_pgn_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(PGNParsingCancelledError()),
    )
    worker = PgnIndexWorker(text="ignored")
    results = []
    worker.cancelled.connect(lambda: results.append("cancelled"))

    worker.run()

    assert results == ["cancelled"]


@pytest.mark.parametrize(
    ("error", "expected_fragment"),
    [
        (PGNFileTooLargeError(2_000_000, 1_000_000), "The limit is"),
        (PGNTooManyGamesError(500, 200), "more than 200 games"),
        (PGNImportError("bad pgn"), "bad pgn"),
        (RuntimeError("boom"), "empty or corrupted"),
    ],
)
def test_worker_maps_failures_to_user_messages(
    qapp, monkeypatch, error, expected_fragment
):
    monkeypatch.setattr(
        "src.workers.imports.pgn_worker.PGNParser.index_pgn_text",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(error),
    )
    worker = PgnIndexWorker(text="ignored")
    failures = []
    worker.failed.connect(failures.append)

    worker.run()

    assert len(failures) == 1
    assert expected_fragment in failures[0]
