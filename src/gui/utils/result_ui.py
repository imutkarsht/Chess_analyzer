# SPDX-License-Identifier: GPL-3.0-only
"""Shared result labels and tones for history, metrics, and reports."""

from __future__ import annotations

from src.backend.analysis.metrics.filters import resolve_user_side
from src.backend.analysis.metrics.models import Outcome, outcome_for
from src.gui.theme.typography import TextTone
from src.i18n import tr
from src.utils.config import ConfigManager


def game_result_tone(
    result: str | None,
    white_name: str = "",
    black_name: str = "",
    usernames: set[str] | None = None,
) -> TextTone:
    """Resolve a game result to a POV tone using saved usernames, or ACCENT."""
    clean = (result or "").strip()
    saved = set(ConfigManager().player_usernames) if usernames is None else usernames
    side = resolve_user_side(white_name, black_name, saved)
    if side is None or clean in ("", "*"):
        return TextTone.ACCENT
    if clean in ("1/2-1/2", "½-½", "0.5-0.5"):
        return TextTone.RESULT_DRAW
    if clean not in ("1-0", "0-1"):
        return TextTone.ACCENT
    return result_tone(clean, side)


def result_tone(result: str | None, user_color: str | None) -> TextTone:
    """Resolve a game result to a semantic tone from the user's perspective."""
    if not user_color:
        return TextTone.RESULT_DRAW

    outcome = outcome_for(result or "", user_color)
    if outcome is Outcome.WIN:
        return TextTone.RESULT_WIN
    if outcome is Outcome.LOSS:
        return TextTone.RESULT_LOSS
    return TextTone.RESULT_DRAW


def result_text(result: str | None) -> str:
    """Human-readable result label used by the share report."""
    resolver = {
        "1-0": lambda: tr("share.result.white_wins"),
        "0-1": lambda: tr("share.result.black_wins"),
        "1/2-1/2": lambda: tr("share.result.draw"),
    }.get(result or "")
    return resolver() if resolver is not None else tr("share.result.in_progress")


def termination_suffix(mode: str | None) -> str:
    """Short termination phrase appended to the result label."""
    if mode == "resignation":
        return tr("share.termination.resignation")
    if mode in {"timeout", "timeout_insufficient"}:
        return tr("share.termination.timeout")
    return ""


def result_display(result: str | None, termination_mode: str | None) -> str:
    """Uppercase result label with an optional termination suffix."""
    outcome = result_text(result).upper()
    suffix = termination_suffix(termination_mode)
    return (
        tr("share.result.display_with_suffix", outcome=outcome, suffix=suffix.upper())
        if suffix
        else outcome
    )


_TERMINATION_DRAW_FORMATTERS = {
    "stalemate": lambda: tr("game.termination.stalemate"),
    "insufficient_material": lambda: tr("game.termination.insufficient_material"),
    "threefold_repetition": lambda: tr("game.termination.repetition"),
    "fifty_moves": lambda: tr("game.termination.fifty_moves"),
    "timeout_insufficient": lambda: tr("game.termination.timeout_insufficient"),
    "agreed_draw": lambda: tr("game.termination.agreed_draw"),
    "unterminated": lambda: tr("game.termination.unterminated"),
}

_TERMINATION_WINNER_FORMATTERS = {
    "checkmate": (
        lambda winner: tr("game.termination.checkmate.winner", winner=winner),
        lambda: tr("game.termination.checkmate.generic"),
    ),
    "resignation": (
        lambda winner: tr("game.termination.resignation.winner", winner=winner),
        lambda: tr("game.termination.resignation.generic"),
    ),
    "abandonment": (
        lambda winner: tr("game.termination.abandonment.winner", winner=winner),
        lambda: tr("game.termination.abandonment.generic"),
    ),
    "timeout": (
        lambda winner: tr("game.termination.timeout.winner", winner=winner),
        lambda: tr("game.termination.timeout.generic"),
    ),
    "rules_violation": (
        lambda winner: tr("game.termination.rules_violation.winner", winner=winner),
        lambda: tr("game.termination.rules_violation.generic"),
    ),
}


def format_termination_description(
    mode: str | None,
    result: str | None,
    white: str | None = None,
    black: str | None = None,
    fallback: str | None = None,
) -> str:
    """Format a localized termination description from canonical mode and result."""
    normalized_mode = (mode or "").strip().lower()
    if normalized_mode in _TERMINATION_DRAW_FORMATTERS:
        return _TERMINATION_DRAW_FORMATTERS[normalized_mode]()
    if normalized_mode in _TERMINATION_WINNER_FORMATTERS:
        with_winner, generic = _TERMINATION_WINNER_FORMATTERS[normalized_mode]
        normalized_result = (result or "").strip()
        if normalized_result == "1-0":
            return with_winner(white or tr("dialog.promotion.white"))
        if normalized_result == "0-1":
            return with_winner(black or tr("dialog.promotion.black"))
        return generic()
    return fallback or ""


def game_outcome_summary(game) -> str:
    """Return a concise localized outcome line like ``Player won by checkmate``."""
    meta = game.metadata
    white = (meta.white or "").strip()
    black = (meta.black or "").strip()
    result = (meta.result or "").strip()

    term_mode = getattr(meta, "termination_mode", None)
    term_desc = getattr(meta, "termination_description", None)
    if not term_desc or term_desc.lower() == "normal":
        from src.backend.domain.termination import detect_termination

        variant = (meta.headers.get("Variant", "") if getattr(meta, "headers", None) else "").lower()
        is_960 = "chess960" in variant or "fischer" in variant
        term_mode, term_desc = detect_termination(
            headers={
                "Result": result or "*",
                "White": white or "White",
                "Black": black or "Black",
                "Termination": getattr(meta, "termination", "") or "",
            },
            moves=getattr(game, "moves", []) or [],
            starting_fen=getattr(meta, "starting_fen", None),
            chess960=is_960,
        )

    fallback = term_desc if term_desc and term_desc.lower() != "normal" else result_text(result)
    return format_termination_description(
        term_mode,
        result,
        white or None,
        black or None,
        fallback=fallback,
    )
