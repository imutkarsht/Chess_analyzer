# SPDX-License-Identifier: GPL-3.0-only
"""Stockfish performance presets shared by settings and the engine config."""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.constants import (
    DEFAULT_ANALYSIS_DEPTH,
    DEFAULT_ENGINE_HASH_MB,
    DEFAULT_ENGINE_THREADS,
    DEFAULT_LIVE_ANALYSIS_TIME,
    DEFAULT_LIVE_MULTI_PV,
    DEFAULT_MULTI_PV,
)
from src.i18n import tr, trn

CUSTOM_PRESET = "custom"
DEFAULT_PRESET = "light"

MANAGED_KEYS = (
    "engine_threads",
    "engine_hash",
    "analysis_depth",
    "time_per_move",
    "multi_pv",
    "live_analysis_time",
    "live_multi_pv",
)


@dataclass(frozen=True)
class AnalysisPreset:
    """One selectable Stockfish performance profile."""

    key: str
    _title_builder: Callable[[], str]
    _tagline_builder: Callable[[], str]
    icon: str
    tint: str
    strength: int
    settings: tuple[tuple[str, Any], ...]

    @property
    def title(self) -> str:
        return self._title_builder()

    @property
    def tagline(self) -> str:
        return self._tagline_builder()

    def values(self, cpu_count: int | None = None) -> dict[str, Any]:
        threads = int(dict(self.settings)["engine_threads"])
        actual_cpu = max(1, int(cpu_count or os.cpu_count() or 1))
        return {
            **dict(self.settings),
            "engine_threads": min(threads, actual_cpu),
        }


PRESETS: tuple[AnalysisPreset, ...] = (
    AnalysisPreset(
        "light",
        lambda: tr("settings.analysis_preset.light.title"),
        lambda: tr("settings.analysis_preset.light.tagline"),
        "leaf",
        "green",
        1,
        (
            ("engine_threads", DEFAULT_ENGINE_THREADS),
            ("engine_hash", DEFAULT_ENGINE_HASH_MB),
            ("analysis_depth", DEFAULT_ANALYSIS_DEPTH),
            ("time_per_move", 1.0),
            ("multi_pv", DEFAULT_MULTI_PV),
            ("live_analysis_time", DEFAULT_LIVE_ANALYSIS_TIME),
            ("live_multi_pv", DEFAULT_LIVE_MULTI_PV),
        ),
    ),
    AnalysisPreset(
        "balanced",
        lambda: tr("settings.analysis_preset.balanced.title"),
        lambda: tr("settings.analysis_preset.balanced.tagline"),
        "bolt",
        "amber",
        2,
        (
            ("engine_threads", 2),
            ("engine_hash", 256),
            ("analysis_depth", 18),
            ("time_per_move", 2.0),
            ("multi_pv", 3),
            ("live_analysis_time", 1.0),
            ("live_multi_pv", 3),
        ),
    ),
    AnalysisPreset(
        "deep",
        lambda: tr("settings.analysis_preset.deep.title"),
        lambda: tr("settings.analysis_preset.deep.tagline"),
        "gem",
        "violet",
        3,
        (
            ("engine_threads", 4),
            ("engine_hash", 512),
            ("analysis_depth", 22),
            ("time_per_move", 5.0),
            ("multi_pv", 4),
            ("live_analysis_time", 2.0),
            ("live_multi_pv", 4),
        ),
    ),
)

PRESET_BY_KEY = {preset.key: preset for preset in PRESETS}
PRESET_KEYS = tuple(PRESET_BY_KEY)


def resolve_preset(key: str, cpu_count: int | None = None) -> dict[str, Any]:
    """Return the effective settings for one preset on this machine."""
    preset = PRESET_BY_KEY.get(str(key))
    return preset.values(cpu_count) if preset is not None else {}


def matches_preset(
    values: dict[str, Any],
    key: str,
    cpu_count: int | None = None,
) -> bool:
    """True when every managed setting matches the resolved preset."""
    preset = PRESET_BY_KEY.get(str(key))
    if preset is None:
        return False
    resolved = preset.values(cpu_count)
    for managed_key, expected in resolved.items():
        try:
            actual = float(values.get(managed_key, expected))
            target = float(expected)
        except (TypeError, ValueError):
            return False
        if abs(actual - target) > 1e-6:
            return False
    return True


def infer_preset(
    values: dict[str, Any],
    cpu_count: int | None = None,
) -> str:
    """Return the matching preset, or ``custom`` when the values are custom."""
    for preset in PRESETS:
        if matches_preset(values, preset.key, cpu_count):
            return preset.key
    return CUSTOM_PRESET


def spec_items(key: str, cpu_count: int | None = None) -> tuple[tuple[str, str], ...]:
    """Labeled card values for the preset spec grid."""
    values = resolve_preset(key, cpu_count)
    if not values:
        return ()
    live_lines = int(values["live_multi_pv"])
    return (
        (tr("settings.analysis_preset.spec.threads"), str(int(values["engine_threads"]))),
        (
            tr("settings.analysis_preset.spec.hash"),
            tr("settings.analysis_preset.spec.hash_value", mb=int(values["engine_hash"])),
        ),
        (tr("settings.analysis_preset.spec.depth"), str(int(values["analysis_depth"]))),
        (
            tr("settings.analysis_preset.spec.time"),
            tr("settings.analysis_preset.spec.time_value", seconds=f"{float(values['time_per_move']):g}"),
        ),
        (tr("settings.analysis_preset.spec.full_lines"), str(int(values["multi_pv"]))),
        (
            tr("settings.analysis_preset.spec.live"),
            trn(
                "settings.analysis_preset.spec.live_value",
                live_lines,
                seconds=f"{float(values['live_analysis_time']):g}",
                lines=live_lines,
            ),
        ),
    )


__all__ = [
    "AnalysisPreset",
    "CUSTOM_PRESET",
    "DEFAULT_PRESET",
    "MANAGED_KEYS",
    "PRESETS",
    "PRESET_BY_KEY",
    "PRESET_KEYS",
    "infer_preset",
    "matches_preset",
    "resolve_preset",
    "spec_items",
]
