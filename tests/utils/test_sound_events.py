# SPDX-License-Identifier: GPL-3.0-only
"""Move-to-sound resolution and the sound event registry."""

from __future__ import annotations

import pytest

from src.utils.sound_events import (
    CAPTURE_SOUND,
    CASTLE_SOUND,
    CHECK_SOUND,
    GAME_END_SOUND,
    MOVE_SOUND,
    SOUND_EVENTS,
    resolve_move_sound,
)

START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

# Both castles legal for both colours; also a valid Chess960 arrangement.
CASTLE_FEN = "r3k2r/pppppppp/8/8/8/8/PPPPPPPP/R3K2R w KQkq - 0 1"

# Derived from Chess960 start position 2 with blockers removed: rooks on the
# e- and h-files, king on the g-file. Only parseable with chess960=True, so
# it guards the AGENTS.md invariant that boards are built with the flag set.
CHESS960_FEN = "4r1kr/8/8/8/8/8/8/4R1KR w KQkq - 0 1"


@pytest.mark.parametrize(
    ("fen", "san", "expected"),
    [
        # Plain move.
        (START_FEN, "e4", MOVE_SOUND),
        # Plain capture.
        ("4k3/8/8/3q4/4P3/8/8/4K3 w - - 0 1", "exd5", CAPTURE_SOUND),
        # En passant is a capture.
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "exd6", CAPTURE_SOUND),
        # Castling both sides, both directions.
        (CASTLE_FEN, "O-O", CASTLE_SOUND),
        (CASTLE_FEN, "O-O-O", CASTLE_SOUND),
        (CASTLE_FEN.replace(" w ", " b "), "O-O", CASTLE_SOUND),
        (CASTLE_FEN.replace(" w ", " b "), "O-O-O", CASTLE_SOUND),
        # Chess960 castling with rooks off the a/h files.
        (CHESS960_FEN, "O-O", CASTLE_SOUND),
        (CHESS960_FEN.replace(" w ", " b "), "O-O", CASTLE_SOUND),
        # Promotion without capture or check keeps the plain-move click until
        # the dedicated promotion event lands (plan: new-events phase).
        ("8/P7/8/4k3/8/8/8/4K3 w - - 0 1", "a8=Q", MOVE_SOUND),
        # Capture-promotion with check: check outranks capture.
        ("3rkr2/4P3/8/8/8/8/8/4K3 w - - 0 1", "exd8=Q+", CHECK_SOUND),
        # Check without mate.
        ("5k2/8/8/8/8/8/8/4R1K1 w - - 0 1", "Re8+", CHECK_SOUND),
        # Mate, including compound capture-mate: mate outranks everything.
        ("6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1", "Re8#", GAME_END_SOUND),
        (
            "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4",
            "Qxf7#",
            GAME_END_SOUND,
        ),
        # Castling that gives check resolves to check (historical priority).
        # The f-file is left open so the castled rook checks the f8 king.
        (
            "5k2/8/8/8/8/8/PPPPP1PP/R3K2R w KQkq - 0 1",
            "O-O+",
            CHECK_SOUND,
        ),
    ],
)
def test_resolve_move_sound(fen, san, expected):
    """Each move shape resolves to its event with historical priorities."""
    assert resolve_move_sound(fen, san) == expected


def test_unparseable_input_falls_back_to_plain_move():
    """Corrupt FEN or SAN never breaks navigation."""
    assert resolve_move_sound("not a fen", "e4") == MOVE_SOUND
    assert resolve_move_sound(START_FEN, "Zz9??") == MOVE_SOUND


def test_resolver_only_returns_registered_events():
    """Every resolver outcome must be backed by a registry entry."""
    samples = [
        resolve_move_sound(START_FEN, "e4"),
        resolve_move_sound(CASTLE_FEN, "O-O"),
        resolve_move_sound(CASTLE_FEN, "O-O-O"),
        resolve_move_sound("6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1", "Re8#"),
    ]
    for event in samples:
        assert event in SOUND_EVENTS


def test_registry_files_are_unique():
    """Two events must never share a WAV."""
    filenames = [event.filename for event in SOUND_EVENTS.values()]
    assert len(filenames) == len(set(filenames))


def test_registry_covers_resolver_constants():
    """Event name constants stay in sync with the registry keys."""
    for name in (MOVE_SOUND, CAPTURE_SOUND, CHECK_SOUND, CASTLE_SOUND, GAME_END_SOUND):
        assert name in SOUND_EVENTS
