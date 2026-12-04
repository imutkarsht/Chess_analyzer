# SPDX-License-Identifier: GPL-3.0-only
"""Behaviour lock for accuracy and win-probability mathematics.

The golden file pins the current reviewed outputs. A change to the formula,
curve constants, weighting, or floor must be reviewed as an algorithm change.
"""

from __future__ import annotations

import pytest

from src.backend.analysis.math_utils import (
    aggregate_accuracy,
    apply_accuracy_floor,
    calculate_move_accuracy,
    calculate_volatility_weights,
    get_cp,
    get_win_probability,
    harmonic_mean,
    std_dev,
    weighted_mean,
)
from src.constants import MIN_MOVE_ACCURACY
from tests.support.golden import assert_golden


def _snapshot() -> dict:
    return {
        "win_probability": [
            {"cp": cp, "mate": None, "value": get_win_probability(cp, None)}
            for cp in (-1000, -300, -100, 0, 100, 300, 1000)
        ]
        + [
            {"cp": None, "mate": mate, "value": get_win_probability(None, mate)}
            for mate in (-3, -1, 1, 3)
        ]
        + [{"cp": None, "mate": None, "value": get_win_probability(None, None)}],
        "move_accuracy": [
            {"before": before, "after": after, "value": calculate_move_accuracy(before, after)}
            for before, after in (
                (0.5, 0.5),
                (0.5, 0.6),
                (0.9, 0.5),
                (0.8, 0.2),
                (0.5, 0.0),
                (1.0, 0.0),
            )
        ],
        "aggregate_accuracy": [
            {
                "accuracies": accuracies,
                "win_percents": win_percents,
                "value": aggregate_accuracy(accuracies, win_percents),
            }
            for accuracies, win_percents in (
                ([], []),
                ([90.0], [0.8]),
                ([90.0, 20.0, 100.0], [0.8, 0.5, 0.9]),
                ([10.0] * 20, [0.5] * 20),
            )
        ],
        "floor": [apply_accuracy_floor(value) for value in (0.0, 9.99, 10.0, 100.0)],
    }


def test_accuracy_math_matches_the_reviewed_golden():
    assert_golden(_snapshot(), "accuracy/cases.json", tolerance=1e-6)


def test_accuracy_floor_is_the_documented_constant():
    assert MIN_MOVE_ACCURACY == 10.0
    assert apply_accuracy_floor(0.0) == 10.0
    assert apply_accuracy_floor(9.999) == 10.0
    assert apply_accuracy_floor(10.0) == 10.0
    assert apply_accuracy_floor(100.0) == 100.0


def test_move_accuracy_rewards_holding_or_gaining_win_probability():
    assert calculate_move_accuracy(0.5, 0.5) == pytest.approx(100.0)
    assert calculate_move_accuracy(0.5, 0.7) == pytest.approx(100.0)


def test_move_accuracy_decays_as_the_loss_grows():
    before = 0.9
    values = [
        calculate_move_accuracy(before, after)
        for after in (0.9, 0.8, 0.7, 0.6, 0.4, 0.2, 0.0)
    ]

    assert values == sorted(values, reverse=True)
    assert values[0] == pytest.approx(100.0)
    assert values[-1] < values[0]


def test_aggregate_accuracy_is_bounded_by_its_inputs_and_floor():
    accuracies = [90.0, 20.0, 100.0]
    score = aggregate_accuracy(accuracies, [0.8, 0.5, 0.9])

    assert min(accuracies) <= score <= max(accuracies)
    assert aggregate_accuracy([], []) == 0.0
    assert aggregate_accuracy([90.0], [0.8]) == 90.0
    assert aggregate_accuracy([0.0, 0.0], [0.5, 0.5]) >= MIN_MOVE_ACCURACY


def test_win_probability_is_symmetric_around_zero():
    for cp in (10, 100, 300, 1000):
        assert get_win_probability(cp, None) + get_win_probability(-cp, None) == pytest.approx(
            1.0
        )
    assert get_win_probability(None, 2) == 1.0
    assert get_win_probability(None, -2) == 0.0
    assert get_win_probability(None, None) == 0.5


def test_volatility_weights_stay_aligned_and_bounded():
    win_percents = [0.5, 0.55, 0.2, 0.8, 0.6, 0.7, 0.4, 0.9, 0.3, 0.5]
    weights = calculate_volatility_weights(win_percents, window_size=4)

    assert len(weights) == len(win_percents)
    assert all(0.5 <= weight <= 12.0 for weight in weights)
    assert calculate_volatility_weights([], window_size=4) == []


@pytest.mark.parametrize(
    ("cp", "mate", "expected"),
    [(None, None, 0), (120, None, 120), (None, 4, 2000), (None, -3, -2000)],
)
def test_get_cp_caps_mate_scores(cp, mate, expected):
    assert get_cp(cp, mate) == expected


@pytest.mark.parametrize(("cp", "expected"), [(50_000, 1.0), (-50_000, 0.0)])
def test_win_probability_handles_extreme_scores(cp, expected):
    assert get_win_probability(cp, None) == expected


def test_weighted_mean_handles_weights_and_mismatched_lengths():
    assert weighted_mean([10.0, 20.0], [1.0, 3.0]) == 17.5
    assert weighted_mean([10.0, 20.0], [0.0, 0.0]) == 15.0
    assert weighted_mean([10.0, 20.0, 999.0], [1.0, 1.0]) == 15.0
    assert weighted_mean([], []) == 0.0


def test_harmonic_mean_ignores_non_positive_values():
    assert harmonic_mean([]) == 0.0
    assert harmonic_mean([0.0, -5.0]) == 0.0
    assert harmonic_mean([100.0, 0.0, 50.0]) == pytest.approx(200.0 / 3.0)


def test_std_dev_of_known_sequence():
    assert std_dev([5.0]) == 0.0
    assert std_dev([2, 4, 4, 4, 5, 5, 7, 9]) == 2.0
