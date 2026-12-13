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
PROMOTION_SOUND = "promotion"
GAME_START_SOUND = "game_start"
GAME_END_SOUND = "game_end"
GAME_LOAD_SOUND = "game_load"
ANALYSIS_COMPLETE_SOUND = "analysis_complete"
ILLEGAL_SOUND = "illegal"
BLUNDER_SOUND = "blunder"
MISTAKE_SOUND = "mistake"
BRILLIANT_SOUND = "brilliant"


# Sound themes: complete packs that change timbre, never meaning. Every
# theme ships every event WAV, and classic_wood is the permanent fallback.
SOUND_THEME_CLASSIC = "classic_wood"
SOUND_THEME_STONE = "stone"
SOUND_THEME_SOFT = "soft"
SOUND_THEMES: tuple[str, ...] = (
    SOUND_THEME_CLASSIC,
    SOUND_THEME_STONE,
    SOUND_THEME_SOFT,
)
DEFAULT_SOUND_THEME = SOUND_THEME_CLASSIC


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
    PROMOTION_SOUND: SoundEvent("promotion.wav", SOUND_CATEGORY_BOARD),
    GAME_START_SOUND: SoundEvent("game_start.wav", SOUND_CATEGORY_GAME),
    GAME_END_SOUND: SoundEvent("game_end.wav", SOUND_CATEGORY_GAME),
    GAME_LOAD_SOUND: SoundEvent("game_load.wav", SOUND_CATEGORY_GAME),
    ANALYSIS_COMPLETE_SOUND: SoundEvent(
        "analysis_complete.wav", SOUND_CATEGORY_FEEDBACK
    ),
    ILLEGAL_SOUND: SoundEvent("illegal.wav", SOUND_CATEGORY_FEEDBACK),
    BLUNDER_SOUND: SoundEvent("blunder.wav", SOUND_CATEGORY_COACHING),
    MISTAKE_SOUND: SoundEvent("mistake.wav", SOUND_CATEGORY_COACHING),
    BRILLIANT_SOUND: SoundEvent("brilliant.wav", SOUND_CATEGORY_COACHING),
}

# Coaching coverage is deliberately sparse so an audio cue still means
# something: only the classifications a player must see. Inaccuracy and Miss
# stay silent by design.
_COACHING_BY_CLASSIFICATION: dict[str, str] = {
    "Blunder": BLUNDER_SOUND,
    "Mistake": MISTAKE_SOUND,
    "Brilliant": BRILLIANT_SOUND,
}


def resolve_coaching_sound(classification: str | None) -> str | None:
    """Coaching event for a move classification, or ``None`` to stay silent."""
    if not classification:
        return None
    return _COACHING_BY_CLASSIFICATION.get(classification)


def resolve_selected_move_sound(
    fen_before: str,
    san: str,
    classification: str | None = None,
    *,
    coaching_enabled: bool = False,
) -> str:
    """Exactly one cue for a move shown in review: the biggest fact wins.

    Priority: a mating move beats everything; with coaching enabled the
    coaching annotation outranks the physical move facts (a blunder capture
    announces the blunder); otherwise the board priority applies
    (promotion > check > capture > castle > move). No stacked cues.
    """
    event = resolve_move_sound(fen_before, san)
    if event == GAME_END_SOUND:
        return event
    if coaching_enabled:
        coaching = resolve_coaching_sound(classification)
        if coaching:
            return coaching
    return event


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
    # A promotion is the rarest thing a move can be, so it outranks check
    # and capture: exd8=Q+ announces the new queen, not the check.
    if move.promotion:
        return PROMOTION_SOUND
    if board.is_check():
        return CHECK_SOUND
    if is_capture:
        return CAPTURE_SOUND
    if is_castling:
        return CASTLE_SOUND
    return MOVE_SOUND


__all__ = [
    "ANALYSIS_COMPLETE_SOUND",
    "BLUNDER_SOUND",
    "BRILLIANT_SOUND",
    "CAPTURE_SOUND",
    "CASTLE_SOUND",
    "CHECK_SOUND",
    "GAME_END_SOUND",
    "GAME_LOAD_SOUND",
    "GAME_START_SOUND",
    "ILLEGAL_SOUND",
    "MISTAKE_SOUND",
    "MOVE_SOUND",
    "PROMOTION_SOUND",
    "DEFAULT_SOUND_THEME",
    "SOUND_CATEGORY_BOARD",
    "SOUND_CATEGORY_COACHING",
    "SOUND_CATEGORY_FEEDBACK",
    "SOUND_CATEGORY_GAME",
    "SOUND_EVENTS",
    "SOUND_THEMES",
    "SOUND_THEME_CLASSIC",
    "SOUND_THEME_SOFT",
    "SOUND_THEME_STONE",
    "SoundEvent",
    "resolve_coaching_sound",
    "resolve_move_sound",
    "resolve_played_move_sound",
    "resolve_selected_move_sound",
]
