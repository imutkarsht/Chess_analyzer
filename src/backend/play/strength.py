# SPDX-License-Identifier: GPL-3.0-only
"""Calibrated engine strength profiles with dynamic UCI_Elo bounds."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.backend.play.models import StrengthProfile

STRENGTH_PRESETS: tuple[StrengthProfile, ...] = (
    StrengthProfile("beginner", "Beginner", elo=800, skill_level=1, depth_cap=2, move_time_s=0.3),
    StrengthProfile("casual", "Casual", elo=1200, skill_level=4, depth_cap=4, move_time_s=0.4),
    StrengthProfile("club", "Club", elo=1500, move_time_s=0.6),
    StrengthProfile("intermediate", "Intermediate", elo=1800, move_time_s=0.8),
    StrengthProfile("advanced", "Advanced", elo=2200, move_time_s=1.0),
    StrengthProfile("master", "Master", elo=2600, move_time_s=1.2),
    StrengthProfile("max", "Full Strength", elo=None, move_time_s=1.5),
)

_PRESETS_BY_ID = {preset.profile_id: preset for preset in STRENGTH_PRESETS}


def preset_by_id(profile_id: str) -> StrengthProfile:
    return _PRESETS_BY_ID.get(profile_id, _PRESETS_BY_ID["club"])


def label_for_elo(elo: int | None) -> str:
    if elo is None:
        return "Full Strength"
    if elo < 1000:
        return "Beginner"
    if elo < 1400:
        return "Casual"
    if elo < 1700:
        return "Club"
    if elo < 2100:
        return "Intermediate"
    if elo < 2500:
        return "Advanced"
    if elo < 2900:
        return "Master"
    return "Max"


def profile_for_elo(elo: int) -> StrengthProfile:
    """Build a strength profile for a custom slider Elo (600–3200)."""
    clamped = max(600, min(3200, int(elo)))
    if clamped >= 3150:
        return StrengthProfile(
            profile_id="max",
            label="Full Strength",
            elo=None,
            move_time_s=1.5,
        )
    skill: int | None = None
    depth: int | None = None
    if clamped < 1350:
        # Map 600..1349 smoothly onto Stockfish Skill Level 0..6 and shallow depth.
        ratio = (clamped - 600) / 750.0
        skill = max(0, min(6, round(ratio * 6)))
        depth = 2 if clamped < 950 else (3 if clamped < 1150 else 4)
    move_time = 0.35 + ((clamped - 600) / 2600.0) * 1.05
    return StrengthProfile(
        profile_id=f"elo_{clamped}",
        label=label_for_elo(clamped),
        elo=clamped,
        skill_level=skill,
        depth_cap=depth,
        move_time_s=round(move_time, 2),
    )


def uci_options_for(
    profile: StrengthProfile,
    available_options: Mapping[str, Any],
) -> tuple[dict[str, int | bool], int | None]:
    """Compute safe UCI options and optional depth cap for a live engine.

    Reads ``UCI_Elo.min`` / ``UCI_Elo.max`` dynamically so older and newer
    Stockfish builds (1320 vs 1350 floor) and non-Stockfish UCI engines never
    fail on out-of-range or unsupported options.
    """
    opts: dict[str, int | bool] = {}
    depth_cap = profile.depth_cap

    has_limit = "UCI_LimitStrength" in available_options
    elo_opt = available_options.get("UCI_Elo")
    has_elo = elo_opt is not None
    has_skill = "Skill Level" in available_options

    if profile.elo is None:
        if has_limit:
            opts["UCI_LimitStrength"] = False
        if has_skill:
            opts["Skill Level"] = 20
        return opts, None

    if has_limit and has_elo:
        elo_min = int(getattr(elo_opt, "min", 1320) or 1320)
        elo_max = int(getattr(elo_opt, "max", 3190) or 3190)
        if profile.elo >= elo_min:
            opts["UCI_LimitStrength"] = True
            opts["UCI_Elo"] = min(elo_max, max(elo_min, profile.elo))
            return opts, None

        # Below engine's UCI_Elo floor: fall back to Skill Level + depth cap.
        opts["UCI_LimitStrength"] = False
        if has_skill:
            if profile.skill_level is not None:
                opts["Skill Level"] = max(0, min(20, profile.skill_level))
            else:
                ratio = max(0.0, (profile.elo - 600) / max(1, elo_min - 600))
                opts["Skill Level"] = max(0, min(6, round(ratio * 6)))
        if depth_cap is None:
            depth_cap = 2 if profile.elo < 950 else (3 if profile.elo < 1150 else 4)
        return opts, depth_cap

    # Engine lacks UCI_LimitStrength / UCI_Elo: degrade gracefully to Skill Level.
    if has_skill:
        if profile.skill_level is not None:
            opts["Skill Level"] = max(0, min(20, profile.skill_level))
        else:
            ratio = max(0.0, min(1.0, (profile.elo - 600) / 2600.0))
            opts["Skill Level"] = max(0, min(20, round(ratio * 20)))
    return opts, depth_cap
