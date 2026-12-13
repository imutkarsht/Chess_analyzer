# SPDX-License-Identifier: GPL-3.0-only
"""Sound event registry and move-to-sound resolution.

One source of truth for which audio file backs which logical sound event, plus
a pure resolver that maps a played move to its event by inspecting the move
with python-chess instead of pattern-matching the SAN string. Boards are
always rebuilt with ``chess960=True`` so Chess960 castling resolves correctly.
"""

from __future__ import annotations

from dataclasses import dataclass

import chess

from src.utils.logger import logger

# Categories group events for per-category enable/volume customization and
# diagnostics. Feedback and coaching arrive with the new synthesized events.
SOUND_CATEGORY_BOARD = "board"
SOUND_CATEGORY_GAME = "game"
SOUND_CATEGORY_FEEDBACK = "feedback"
SOUND_CATEGORY_COACHING = "coaching"

# Canonical event names. Call sites use these constants instead of raw strings
# so renames stay greppable.
MOVE_SOUND = "move"
CAPTURE_SOUND = "capture"
CHECK_SOUND = "check"
CASTLE_SOUND = "castle"
GAME_END_SOUND = "game_end"
NOTIFY_SOUND = "notify"
# Rejected move feedback. The backing WAV arrives with the new synthesized
# events phase; until then playback of this event is a silent no-op.
ILLEGAL_SOUND = "illegal"


@dataclass(frozen=True)
class SoundEvent:
    """Backing file and category for one sound event."""

    filename: str
    category: str


SOUND_EVENTS: dict[str, SoundEvent] = {
    MOVE_SOUND: SoundEvent("move.wav", SOUND_CATEGORY_BOARD),
    CAPTURE_SOUND: SoundEvent("capture.wav", SOUND_CATEGORY_BOARD),
    CHECK_SOUND: SoundEvent("check.wav", SOUND_CATEGORY_BOARD),
    CASTLE_SOUND: SoundEvent("castle.wav", SOUND_CATEGORY_BOARD),
    GAME_END_SOUND: SoundEvent("game_end.wav", SOUND_CATEGORY_GAME),
    # Historical name kept for the game-load cue; a distinct synthesized
    # game_load sound replaces this mapping in the new-events phase.
    NOTIFY_SOUND: SoundEvent("game_start.wav", SOUND_CATEGORY_GAME),
}


def resolve_move_sound(fen_before: str, san: str) -> str:
    """Return the event name for ``san`` played from ``fen_before``.

    Priority mirrors the historical SAN-matching order so this refactor is
    behaviour-preserving: mate, check, capture (including en passant),
    castling, then a plain move. Unparseable input must never break game
    navigation, so it falls back to the plain-move click.
    """
    try:
        board = chess.Board(fen_before, chess960=True)
        move = board.parse_san(san)
    except ValueError:
        logger.warning(f"Sound resolver: unplayable move {san!r} from FEN {fen_before!r}")
        return MOVE_SOUND
    return _classify_move(board, move)


def resolve_played_move_sound(board: chess.Board, move: chess.Move) -> str:
    """Return the event name for a legal ``move`` about to hit ``board``.

    The caller's board is never mutated: classification runs on a copy, so
    the board widget can resolve before it pushes the move itself.
    """
    work = board.copy(stack=False)
    return _classify_move(work, move)


def _classify_move(board: chess.Board, move: chess.Move) -> str:
    """Single classification core shared by both resolver entry points.

    ``board`` must be the pre-move position and may be mutated in place.
    """
    # Capture and castling flags must be read against the pre-move position.
    is_capture = board.is_capture(move)
    is_castling = board.is_castling(move)

    board.push(move)
    if board.is_checkmate():
        return GAME_END_SOUND
    if board.is_check():
        return CHECK_SOUND
    if is_capture:
        return CAPTURE_SOUND
    if is_castling:
        return CASTLE_SOUND
    return MOVE_SOUND


__all__ = [
    "CAPTURE_SOUND",
    "CASTLE_SOUND",
    "CHECK_SOUND",
    "GAME_END_SOUND",
    "ILLEGAL_SOUND",
    "MOVE_SOUND",
    "NOTIFY_SOUND",
    "SOUND_CATEGORY_BOARD",
    "SOUND_CATEGORY_COACHING",
    "SOUND_CATEGORY_FEEDBACK",
    "SOUND_CATEGORY_GAME",
    "SOUND_EVENTS",
    "SoundEvent",
    "resolve_move_sound",
    "resolve_played_move_sound",
]
