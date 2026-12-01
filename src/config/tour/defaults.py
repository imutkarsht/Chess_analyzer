# SPDX-License-Identifier: GPL-3.0-only
"""Default persisted tour state."""

from __future__ import annotations

from typing import Any

TOUR_STATE_SCHEMA = 1


def default_tour_state() -> dict[str, Any]:
    """Return a fresh default state map for the ``tours`` setting."""
    return {
        "schema": TOUR_STATE_SCHEMA,
        "completed": {},
        "dismissed": {},
    }
