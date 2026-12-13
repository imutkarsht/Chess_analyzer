# SPDX-License-Identifier: GPL-3.0-only
"""Move-to-sound resolution and the sound event registry."""

from __future__ import annotations

import pytest

from src.utils.sound_events import (
    BLUNDER_SOUND,
    BRILLIANT_SOUND,
    CAPTURE_SOUND,
    CASTLE_SOUND,
    CHECK_SOUND,
    GAME_END_SOUND,
    MISTAKE_SOUND,
    MOVE_SOUND,
    PROMOTION_SOUND,
    SOUND_EVENTS,
    SOUND_THEMES,
    resolve_coaching_sound,
    resolve_move_sound,
    resolve_played_move_sound,
    resolve_selected_move_sound,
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
        # Promotion outranks check and capture: the new queen is the news.
        ("8/P7/8/4k3/8/8/8/4K3 w - - 0 1", "a8=Q", PROMOTION_SOUND),
        # Capture-promotion with check still announces the promotion.
        ("3rkr2/4P3/8/8/8/8/8/4K3 w - - 0 1", "exd8=Q+", PROMOTION_SOUND),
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


@pytest.mark.parametrize(
    ("fen", "san"),
    [
        (START_FEN, "e4"),
        (CASTLE_FEN, "O-O"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "exd6"),
        ("6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1", "Re8#"),
    ],
)
def test_played_move_resolver_agrees_with_san_resolver(fen, san):
    """The board-object entry point classifies identically to the SAN one."""
    import chess

    board = chess.Board(fen, chess960=True)
    move = board.parse_san(san)
    assert resolve_played_move_sound(board, move) == resolve_move_sound(fen, san)


def test_played_move_resolver_never_mutates_the_callers_board():
    """The board widget resolves before pushing; its board must stay intact."""
    import chess

    board = chess.Board(START_FEN, chess960=True)
    board.push_san("e4")
    board.push_san("e5")
    board.push_san("d4")  # give the stack history and set up a capture
    fen_before = board.fen()
    stack_before = list(board.move_stack)
    move = board.parse_san("exd4")

    event = resolve_played_move_sound(board, move)

    assert event == CAPTURE_SOUND
    assert board.fen() == fen_before
    assert list(board.move_stack) == stack_before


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
    for name in (
        MOVE_SOUND,
        CAPTURE_SOUND,
        CHECK_SOUND,
        CASTLE_SOUND,
        PROMOTION_SOUND,
        GAME_END_SOUND,
    ):
        assert name in SOUND_EVENTS


@pytest.mark.parametrize(
    ("classification", "expected"),
    [
        ("Brilliant", BRILLIANT_SOUND),
        ("Blunder", BLUNDER_SOUND),
        ("Mistake", MISTAKE_SOUND),
        # Deliberately silent classifications: coaching stays sparse so a
        # cue still means something.
        ("Inaccuracy", None),
        ("Miss", None),
        ("Best", None),
        ("Excellent", None),
        ("Good", None),
        ("Book", None),
        (None, None),
        ("", None),
        ("Unknown", None),
    ],
)
def test_resolve_coaching_sound(classification, expected):
    """Only Brilliant, Mistake, and Blunder get coaching audio."""
    assert resolve_coaching_sound(classification) == expected


@pytest.mark.parametrize(
    ("fen", "san", "classification", "coaching_enabled", "expected"),
    [
        # Mate outranks everything, including a coaching annotation.
        (
            "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1",
            "Re8#",
            "Brilliant",
            True,
            GAME_END_SOUND,
        ),
        # Coaching enabled: the annotation outranks the physical facts.
        ("8/P7/8/4k3/8/8/8/4K3 w - - 0 1", "a8=Q", "Brilliant", True, BRILLIANT_SOUND),
        ("8/P7/8/4k3/8/8/8/4K3 w - - 0 1", "a8=Q", None, True, PROMOTION_SOUND),
        (START_FEN, "e4", "Blunder", True, BLUNDER_SOUND),
        (CASTLE_FEN, "O-O", "Mistake", True, MISTAKE_SOUND),
        # Coaching disabled (the default): the board priority applies.
        ("8/P7/8/4k3/8/8/8/4K3 w - - 0 1", "a8=Q", "Brilliant", False, PROMOTION_SOUND),
        (START_FEN, "e4", "Blunder", False, MOVE_SOUND),
        (CASTLE_FEN, "O-O", "Mistake", False, CASTLE_SOUND),
        # No classification on the move: plain board sound either way.
        (START_FEN, "e4", None, True, MOVE_SOUND),
    ],
)
def test_resolve_selected_move_sound_picks_one_cue(
    fen, san, classification, coaching_enabled, expected
):
    """One move, one sound: the most newsworthy fact wins, never stacked."""
    assert (
        resolve_selected_move_sound(
            fen, san, classification, coaching_enabled=coaching_enabled
        )
        == expected
    )


def test_every_registry_sound_is_regenerable():
    """The score-based generator covers every registry event for every theme."""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "_generate_sounds", Path("assets/sounds/_generate_sounds.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    # The script's event names and themes must match the app registry exactly.
    assert set(module.SCORES) == set(SOUND_EVENTS)
    assert set(module.THEMES) == set(SOUND_THEMES)
    for theme in SOUND_THEMES:
        for name in SOUND_EVENTS:
            signal = module.render(name, theme)
            assert signal is not None and signal.size > 0, f"{theme}/{name}"


def test_every_theme_directory_ships_every_event():
    """Bundled theme packs are complete: no event holes in any pack."""
    from pathlib import Path

    sounds_dir = Path("assets/sounds")
    for theme in SOUND_THEMES:
        theme_dir = sounds_dir / theme
        assert theme_dir.exists(), f"missing theme directory: {theme_dir}"
        for event in SOUND_EVENTS.values():
            assert (theme_dir / event.filename).exists(), (
                f"{theme} misses {event.filename}"
            )
