# SPDX-License-Identifier: GPL-3.0-only
"""Behaviour lock for tactical motif detection and hanging-piece facts."""

from __future__ import annotations

import chess

from src.backend.analysis.tactics import (
    detect_candidates,
    detect_tactical_motifs,
    get_hanging_pieces,
)
from src.backend.analysis.tactics.facts import fact_to_dict
from tests.support.factories import STARTING_FEN
from tests.support.golden import assert_golden

MOTIF_CASES = (
    (
        "fork",
        "r3k3/1p6/3B4/1N6/8/8/8/4K3 w - - 0 1",
        "b5c7",
        chess.WHITE,
        None,
    ),
    (
        "pin",
        "r1bqkbnr/pp2pppp/2n5/3p4/4P3/8/PPPPBPPP/RNBQK1NR w KQkq - 0 4",
        "e2b5",
        chess.WHITE,
        None,
    ),
    (
        "discovered_attack",
        "4k3/8/8/8/4N3/8/8/4R2K w - - 0 1",
        "e4f6",
        chess.WHITE,
        None,
    ),
    ("quiet_center_pawn", STARTING_FEN, "e2e4", chess.WHITE, None),
    (
        "vacuous_pin",
        "r2r2k1/1ppqppbp/p1n2np1/3p1b2/3PPB2/P1NB1N1P/1PP2PP1/R2QR1K1 b - - 0 14",
        "d5e4",
        chess.BLACK,
        "Best",
    ),
    (
        "exchange_sacrifice",
        "r2k4/pp1bnppp/3R4/2Pn4/8/8/P1P2PPP/3R2K1 w - - 0 23",
        "d6d7",
        chess.WHITE,
        "Best",
    ),
)

HANGING_CASES = (
    (
        "hanging_pawn_e5",
        "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2",
        chess.BLACK,
    ),
    (
        "queen_attacked_by_lesser",
        "rn1qk1nr/ppp1bppp/1b6/8/3q4/2P5/PP2PPPP/RNB1KBNR w KQkq - 0 5",
        chess.BLACK,
    ),
    (
        "defended_equal_exchange",
        "r1bqkb1r/pppp1ppp/2n5/8/3N4/2P5/PPP1PPPP/R1BQKB1R w KQkq - 1 5",
        chess.WHITE,
    ),
    ("king_in_check", "4q3/8/8/8/8/8/8/4K3 w - - 0 1", chess.WHITE),
)


def _motif_snapshot() -> dict:
    cases = []
    for name, fen, uci, color, classification in MOTIF_CASES:
        before = chess.Board(fen)
        move = chess.Move.from_uci(uci)
        after = before.copy(stack=False)
        after.push(move)
        facts = detect_candidates(
            before, after, move, color, classification=classification
        )
        cases.append(
            {
                "name": name,
                "motifs": detect_tactical_motifs(
                    before, after, move, color, classification=classification
                ),
                "facts": [fact_to_dict(fact) for fact in facts],
            }
        )
    return {"cases": cases}


def _hanging_snapshot() -> dict:
    cases = []
    for name, fen, color in HANGING_CASES:
        items = sorted(
            get_hanging_pieces(chess.Board(fen), color),
            key=lambda item: item["square"],
        )
        cases.append({"name": name, "pieces": items})
    return {"cases": cases}


def test_motif_detection_matches_the_reviewed_golden():
    assert_golden(_motif_snapshot(), "tactics/motifs.json")


def test_hanging_piece_detection_matches_the_reviewed_golden():
    assert_golden(_hanging_snapshot(), "tactics/hanging.json")


def test_quiet_position_has_no_tactical_motifs():
    before = chess.Board(STARTING_FEN)
    move = chess.Move.from_uci("e2e4")
    after = before.copy(stack=False)
    after.push(move)

    assert detect_tactical_motifs(before, after, move, chess.WHITE) == []


def test_king_is_never_reported_as_hanging():
    board = chess.Board("4q3/8/8/8/8/8/8/4K3 w - - 0 1")

    assert get_hanging_pieces(board, chess.WHITE) == []


def test_vacuous_pin_is_not_reported():
    before = chess.Board(
        "r2r2k1/1ppqppbp/p1n2np1/3p1b2/3PPB2/P1NB1N1P/1PP2PP1/R2QR1K1 b - - 0 14"
    )
    move = chess.Move.from_uci("d5e4")
    after = before.copy(stack=False)
    after.push(move)

    motifs = detect_tactical_motifs(before, after, move, chess.BLACK, "Best")

    assert "pin" not in motifs
