# SPDX-License-Identifier: GPL-3.0-only
"""Attach tactical summaries to stored game summary dictionaries."""

from __future__ import annotations

from typing import Any

from src.backend.analysis.tactics.constants import TACTICS_VERSION
from src.backend.analysis.tactics.contexts import parse_positions
from src.backend.analysis.tactics.game import analyze_game_tactics
from src.backend.analysis.tactics.piece_safety import TacticsBoardCache

_REQUIRED_TACTICS_KEYS = (
    "phase_accuracies",
    "hanging_metrics",
    "hung_pieces_details",
)


def has_current_tactics(summary_dict: dict[str, Any] | None) -> bool:
    """Return True when ``summary_dict`` holds current ``TACTICS_VERSION`` data for both sides."""
    if not isinstance(summary_dict, dict):
        return False
    for side in ("white", "black"):
        side_dict = summary_dict.get(side)
        if not isinstance(side_dict, dict):
            return False
        tactics = side_dict.get("tactics")
        if not isinstance(tactics, dict):
            return False
        try:
            version = int(tactics.get("tactics_version", 0))
        except (TypeError, ValueError):
            return False
        if version < TACTICS_VERSION:
            return False
        if any(key not in tactics for key in _REQUIRED_TACTICS_KEYS):
            return False
    return True


def enrich_summary_with_tactics(
    summary_dict: dict[str, Any],
    moves_data: list[dict[str, Any]],
    result: str,
    speed_category: str = "Blitz",
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Compute both sides' tactics and attach them to ``summary_dict``."""
    parsed_positions = parse_positions(moves_data)
    board_cache = TacticsBoardCache()
    tactics_white = analyze_game_tactics(
        moves_data,
        "white",
        result,
        speed_category=speed_category,
        _parsed_positions=parsed_positions,
        _board_cache=board_cache,
    )
    tactics_black = analyze_game_tactics(
        moves_data,
        "black",
        result,
        speed_category=speed_category,
        _parsed_positions=parsed_positions,
        _board_cache=board_cache,
    )

    if "white" not in summary_dict or not isinstance(summary_dict["white"], dict):
        summary_dict["white"] = {}
    if "black" not in summary_dict or not isinstance(summary_dict["black"], dict):
        summary_dict["black"] = {}

    summary_dict["white"]["tactics"] = tactics_white
    summary_dict["black"]["tactics"] = tactics_black
    return summary_dict, tactics_white, tactics_black
