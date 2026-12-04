# SPDX-License-Identifier: GPL-3.0-only
"""GenerateSummaryThread PGN replay and fallback contract."""

from __future__ import annotations

import chess

from src.workers.analysis.summary_worker import GenerateSummaryThread
from tests.support.factories import make_game, make_move


class StubService:
    def __init__(self, reply: str = "Solid game.") -> None:
        self.reply = reply
        self.calls: list[tuple[str, dict, str]] = []

    def generate_summary(self, pgn_text: str, facts: dict, time_stats: str) -> str:
        self.calls.append((pgn_text, facts, time_stats))
        return self.reply


def _game():
    return make_game(
        game_id="summary-1",
        moves=[
            make_move(ply=1, san="e4", uci="e2e4", classification="Best"),
            make_move(
                ply=2,
                san="e5",
                uci="e7e5",
                fen_before=chess.Board().fen(),
                classification="Good",
            ),
        ],
    )


def test_summary_worker_replays_legal_moves_and_emits_text(qapp):
    service = StubService("A clean game.")
    worker = GenerateSummaryThread(service, _game())
    results = []
    worker.finished.connect(results.append)

    worker.run()

    assert results == ["A clean game."]
    pgn_text, facts, time_stats = service.calls[0]
    assert "1. e4 e5" in pgn_text
    assert facts == ""
    assert "Avg think time" in time_stats


def test_summary_worker_uses_san_when_uci_is_missing(qapp):
    game = make_game(moves=[make_move(ply=1, san="e4", uci="", classification="Best")])
    service = StubService()
    worker = GenerateSummaryThread(service, game)
    results = []
    worker.finished.connect(results.append)

    worker.run()

    assert results == ["Solid game."]
    assert "e4" in service.calls[0][0]


def test_summary_worker_reports_service_failure(qapp):
    class FailingService:
        def generate_summary(self, *_args):
            raise ValueError("provider down")

    worker = GenerateSummaryThread(FailingService(), _game())
    results = []
    worker.finished.connect(results.append)

    worker.run()

    assert results == ["Error [ValueError]: provider down"]
