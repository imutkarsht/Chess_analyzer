# SPDX-License-Identifier: GPL-3.0-only
"""Tests for multi-book Polyglot probing."""

from __future__ import annotations

from types import SimpleNamespace

import chess
import pytest

from src.backend.analysis.polyglot_library import (
    PolyglotBookService,
    descriptors_from_config,
    make_book_descriptor,
)
from tests.support.polyglot_books import write_book_from_positions


def _start_book(path, *entries):
    board = chess.Board()
    return write_book_from_positions(
        path,
        [(board, chess.Move.from_uci(uci), weight) for uci, weight in entries],
    )


@pytest.fixture
def books(tmp_path):
    first = _start_book(
        tmp_path / "first.bin",
        ("e2e4", 60),
        ("d2d4", 30),
        ("g1f3", 10),
    )
    second = _start_book(
        tmp_path / "second.bin",
        ("e2e4", 5),
        ("c2c4", 5),
    )
    return [
        make_book_descriptor("First", str(first)),
        make_book_descriptor("Second", str(second)),
    ]


def test_first_policy_uses_highest_priority_book(books):
    service = PolyglotBookService(books, lookup_mode="first")

    probe = service.probe(chess.Board())

    assert [entry.san for entry in probe.entries] == ["e4", "d4", "Nf3"]
    assert [round(entry.share, 2) for entry in probe.entries] == [0.6, 0.3, 0.1]
    assert all(entry.sources == (books[0].id,) for entry in probe.entries)
    assert probe.source_ids == (books[0].id,)


def test_merge_policy_combines_normalized_shares(books):
    service = PolyglotBookService(books, lookup_mode="merge")

    probe = service.probe(chess.Board())

    shares = {entry.san: entry.share for entry in probe.entries}
    assert shares["e4"] == pytest.approx(0.55)
    assert shares["d4"] == pytest.approx(0.15)
    assert shares["Nf3"] == pytest.approx(0.05)
    assert shares["c4"] == pytest.approx(0.25)
    assert sum(shares.values()) == pytest.approx(1.0)
    assert set(probe.source_ids) == {books[0].id, books[1].id}


def test_zero_weight_entries_are_excluded_by_default(tmp_path):
    path = _start_book(
        tmp_path / "zero.bin",
        ("e2e4", 10),
        ("d2d4", 0),
    )
    service = PolyglotBookService([make_book_descriptor("Zero", str(path))])

    default = service.probe(chess.Board())
    include_zero = service.probe(chess.Board(), minimum_weight=0)

    assert [entry.san for entry in default.entries] == ["e4"]
    assert {entry.san for entry in include_zero.entries} == {"e4", "d4"}
    assert service.record_count(service.books[0].id) == 2


def test_missing_and_invalid_books_are_skipped(tmp_path):
    bad = tmp_path / "bad.bin"
    bad.write_bytes(b"not a polyglot book")
    books = [
        make_book_descriptor("Missing", str(tmp_path / "missing.bin")),
        make_book_descriptor("Bad", str(bad)),
    ]
    service = PolyglotBookService(books)

    assert service.probe(chess.Board()).entries == ()
    assert service.record_count(books[1].id) is None


def test_chess960_probe_uses_the_board_context(tmp_path):
    board = chess.Board.from_chess960_pos(518)
    move = chess.Move.from_uci("g1f3")
    path = write_book_from_positions(tmp_path / "960.bin", [(board, move, 10)])
    service = PolyglotBookService(
        [make_book_descriptor("960", str(path))]
    )

    probe = service.probe(board)

    assert probe.entries
    assert probe.entries[0].move == move


def test_descriptors_from_config_deduplicates_and_migrates(tmp_path):
    path = str(tmp_path / "legacy.bin")
    config = SimpleNamespace(
        polyglot_books=[
            {"name": "First", "path": path, "enabled": True},
            {"name": "Duplicate", "path": path, "enabled": True},
        ],
        polyglot_book_path="",
    )

    descriptors = descriptors_from_config(config)
    assert len(descriptors) == 1
    assert descriptors[0].name == "First"

    legacy = descriptors_from_config(
        SimpleNamespace(polyglot_books=[], polyglot_book_path=path)
    )
    assert len(legacy) == 1
    assert legacy[0].name == "legacy"
