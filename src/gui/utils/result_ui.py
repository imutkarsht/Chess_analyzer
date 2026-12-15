# SPDX-License-Identifier: GPL-3.0-only
"""Shared result labels and tones for history, metrics, and reports."""

from __future__ import annotations

from src.backend.analysis.metrics.models import Outcome, outcome_for
from src.gui.theme.typography import TextTone
from src.i18n import tr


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
