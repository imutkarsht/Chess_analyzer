# SPDX-License-Identifier: GPL-3.0-only
"""Attribution guards that decide whether a loss is chargeable."""

from __future__ import annotations

from types import SimpleNamespace

import chess

from src.backend.analysis.tactics.attribution import (
    is_blunder,
    is_sound_move,
    resolve_losses,
)
from src.backend.analysis.tactics.constants import (
    BAD_MOVE_CLASSIFICATIONS,
    GOOD_MOVE_WP_DROP_THRESHOLD,
    SOUND_MOVE_WP_DROP_THRESHOLD,
    WINNING_WP_THRESHOLD,
)


def _ctx(**overrides):
    values = {
        "is_book": False,
        "classification": "Best",
        "wp_drop": 0.0,
        "player_wp_after": 0.5,
        "move_obj": chess.Move.from_uci("e2e4"),
        "board_after": chess.Board(),
        "board_before": chess.Board(),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_sound_moves_cover_book_strong_and_safe_winning_paths():
    assert is_sound_move(_ctx(is_book=True)) is True
    assert is_sound_move(_ctx(classification="Best")) is True
    assert is_sound_move(
        _ctx(
            classification="Good",
            wp_drop=GOOD_MOVE_WP_DROP_THRESHOLD / 2,
        )
    ) is True
    assert is_sound_move(
        _ctx(
            classification="Inaccuracy",
            wp_drop=SOUND_MOVE_WP_DROP_THRESHOLD / 2,
            player_wp_after=WINNING_WP_THRESHOLD,
        )
    ) is True
    assert is_sound_move(
        _ctx(classification="Blunder", wp_drop=1.0, player_wp_after=0.1)
    ) is False


def test_is_blunder_only_accepts_bad_classifications():
    assert is_blunder(_ctx(classification="Blunder")) is True
    assert is_blunder(_ctx(classification="Mistake")) is True
    assert is_blunder(_ctx(classification="Best")) is False


def test_resolve_losses_requires_a_move_and_ignores_sound_moves():
    assert resolve_losses(_ctx(move_obj=None), None, chess.WHITE) == []
    assert resolve_losses(_ctx(classification="Best"), None, chess.WHITE) == []


def test_bad_move_classifications_are_not_empty():
    assert "Blunder" in BAD_MOVE_CLASSIFICATIONS
