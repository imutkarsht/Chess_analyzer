# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the shared Stockfish analysis presets."""

from __future__ import annotations

from src.config.analysis_presets import (
    CUSTOM_PRESET,
    PRESET_KEYS,
    infer_preset,
    matches_preset,
    resolve_preset,
    spec_items,
)


def test_light_preserves_thermal_defaults():
    values = resolve_preset("light", cpu_count=8)

    assert values["engine_threads"] == 1
    assert values["engine_hash"] == 128
    assert values["analysis_depth"] == 16
    assert values["multi_pv"] == 2
    assert values["live_analysis_time"] == 0.5
    assert values["live_multi_pv"] == 2


def test_preset_threads_are_capped_to_cpu_count():
    assert resolve_preset("balanced", cpu_count=1)["engine_threads"] == 1
    assert resolve_preset("balanced", cpu_count=8)["engine_threads"] == 2
    assert resolve_preset("deep", cpu_count=1)["engine_threads"] == 1
    assert resolve_preset("deep", cpu_count=2)["engine_threads"] == 2
    assert resolve_preset("deep", cpu_count=8)["engine_threads"] == 4


def test_balanced_uses_depth_eighteen():
    values = resolve_preset("balanced", cpu_count=8)

    assert values["analysis_depth"] == 18
    assert values["time_per_move"] == 2.0


def test_preset_matching_and_inference():
    balanced = resolve_preset("balanced", cpu_count=8)

    assert matches_preset(balanced, "balanced", cpu_count=8) is True
    assert infer_preset(balanced, cpu_count=8) == "balanced"
    assert infer_preset({**balanced, "analysis_depth": 23}, cpu_count=8) == CUSTOM_PRESET


def test_preset_spec_items_are_labeled_and_complete():
    items = dict(spec_items("deep", cpu_count=8))

    assert items["Threads"] == "4"
    assert items["Hash"] == "512 MB"
    assert items["Depth"] == "22"
    assert items["Time"] == "5 s"
    assert items["Full lines"] == "4"
    assert items["Live"] == "2 s / 4 lines"
    assert PRESET_KEYS == ("light", "balanced", "deep")
