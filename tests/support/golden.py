# SPDX-License-Identifier: GPL-3.0-only
"""Golden-file regression helper for protected algorithms.

Golden files are reviewed expected outputs, not generated snapshots. Set
``UPDATE_GOLDENS=1`` only when deliberately changing protected behaviour.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from tests.support.data import DATA_DIR

GOLDEN_DIR = DATA_DIR / "golden"


def _assert_close(expected: Any, actual: Any, path: Path, tolerance: Any) -> None:
    if isinstance(expected, dict) and isinstance(actual, dict):
        if set(expected) != set(actual):
            missing = sorted(set(expected) - set(actual))
            extra = sorted(set(actual) - set(expected))
            raise AssertionError(
                f"Golden keys differ for {path.name}: missing={missing}, extra={extra}"
            )
        for key in expected:
            child_tolerance = (
                tolerance.get(key, 0.0) if isinstance(tolerance, dict) else tolerance
            )
            _assert_close(expected[key], actual[key], path, child_tolerance)
        return

    if isinstance(expected, list) and isinstance(actual, list):
        if len(expected) != len(actual):
            raise AssertionError(
                f"Golden list length differs for {path.name}: "
                f"expected {len(expected)}, got {len(actual)}"
            )
        for expected_item, actual_item in zip(expected, actual, strict=True):
            _assert_close(expected_item, actual_item, path, tolerance)
        return

    if (
        isinstance(expected, (int, float))
        and isinstance(actual, (int, float))
        and not isinstance(expected, bool)
        and not isinstance(actual, bool)
    ):
        if abs(float(expected) - float(actual)) > float(tolerance):
            raise AssertionError(
                f"Golden value differs for {path.name}: "
                f"expected {expected!r}, got {actual!r} "
                f"(tolerance {tolerance})"
            )
        return

    if expected != actual:
        raise AssertionError(
            f"Golden value differs for {path.name}: expected {expected!r}, got {actual!r}"
        )


def assert_golden(
    actual: Any,
    relative: str | Path,
    *,
    tolerance: Any = 0.0,
) -> None:
    """Compare ``actual`` with a committed golden file, or update it explicitly."""
    path = GOLDEN_DIR / Path(relative)
    if os.environ.get("UPDATE_GOLDENS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        return

    if not path.exists():
        raise AssertionError(
            f"Missing golden file {path}. Run with UPDATE_GOLDENS=1 to create it, "
            "then review the diff before committing."
        )

    expected = json.loads(path.read_text(encoding="utf-8"))
    _assert_close(expected, actual, path, tolerance)
