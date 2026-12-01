# SPDX-License-Identifier: GPL-3.0-only
"""Persisted tour state, version comparison, and legacy migration.

The state is intentionally tolerant: unknown tour IDs and unknown top-level
keys are preserved so a newer build can write state that an older build reads
and rewrites without losing data. Behaviour only consults known IDs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from src.config.tour.defaults import TOUR_STATE_SCHEMA

_VERSION_PART = re.compile(r"\d+")
_VERSION_FORMAT = re.compile(r"^\d+(?:\.\d+)*$")
_KNOWN_KEYS = frozenset({"schema", "completed", "dismissed"})

# Old pre-registry tour keys. The value is the new stable tour ID.
LEGACY_TOUR_IDS: dict[str, str] = {
    "0": "page.analyze",
    "landing": "page.analyze",
    "analysis": "page.analyze",
    "1": "page.explore",
    "explorer": "page.explore",
    "2": "page.history",
    "history": "page.history",
    "3": "page.metrics",
    "metrics": "page.metrics",
    "metrics_drill_down": "page.metrics_drilldown",
    "4": "page.settings",
    "settings": "page.settings",
}


class TourLike(Protocol):
    """Minimal tour shape used by state gates."""

    id: str
    version: int


@dataclass
class TourState:
    """Versioned completion/dismissal state for every known tour."""

    schema: int = TOUR_STATE_SCHEMA
    completed: dict[str, int] = field(default_factory=dict)
    dismissed: dict[str, int] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the ``tours`` config value, preserving unknown keys."""
        payload = dict(self.extra)
        payload["schema"] = int(self.schema)
        payload["completed"] = dict(self.completed)
        payload["dismissed"] = dict(self.dismissed)
        return payload


def parse_version(value: str | int | None) -> tuple[int, ...]:
    """Parse a dotted version into comparable integer parts.

    ``"2.10.0"`` sorts after ``"2.9.9"`` and ``"2.7"`` equals ``"2.7.0"``.
    Suffixes such as ``-beta`` are ignored.
    """
    if value is None:
        return (0,)
    parts = tuple(int(part) for part in _VERSION_PART.findall(str(value)))
    return parts or (0,)


def version_gt(left: str | int | None, right: str | int | None) -> bool:
    """Return True when ``left`` is newer than ``right``."""
    left_parts = parse_version(left)
    right_parts = parse_version(right)
    width = max(len(left_parts), len(right_parts))
    padded_left = left_parts + (0,) * (width - len(left_parts))
    padded_right = right_parts + (0,) * (width - len(right_parts))
    return padded_left > padded_right


def is_valid_version(value: str | None) -> bool:
    """True for dotted numeric versions such as ``2.7`` or ``2.7.0``."""
    return bool(value) and bool(_VERSION_FORMAT.fullmatch(str(value)))


def _coerce_version_map(value: Any) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    versions: dict[str, int] = {}
    for key, raw in value.items():
        if not isinstance(key, str) or not key:
            continue
        try:
            version = int(raw)
        except (TypeError, ValueError):
            continue
        if version < 0:
            continue
        versions[key] = version
    return versions


def migrate_state(raw: Any) -> tuple[TourState, bool]:
    """Normalise saved state and report whether the saved shape changed."""
    if not isinstance(raw, dict):
        return TourState(), True

    schema = raw.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        schema = TOUR_STATE_SCHEMA

    completed = _coerce_version_map(raw.get("completed"))
    dismissed = _coerce_version_map(raw.get("dismissed"))
    extra = {key: value for key, value in raw.items() if key not in _KNOWN_KEYS}

    state = TourState(
        schema=schema,
        completed=completed,
        dismissed=dismissed,
        extra=extra,
    )
    return state, state.to_dict() != raw


def state_from_legacy(legacy: Any) -> TourState:
    """Map the old ``tour_seen_pages`` flags to completed tours at version 1."""
    state = TourState()
    if not isinstance(legacy, dict):
        return state

    for key, seen in legacy.items():
        if not seen:
            continue
        tour_id = LEGACY_TOUR_IDS.get(str(key))
        if tour_id:
            state.completed[tour_id] = max(state.completed.get(tour_id, 0), 1)
    return state


def should_autostart(tour: TourLike, state: TourState) -> bool:
    """True when the tour has not been completed or dismissed at this version."""
    return (
        state.completed.get(tour.id, 0) < tour.version
        and state.dismissed.get(tour.id, 0) < tour.version
    )


def record_completed(tour: TourLike, state: TourState) -> None:
    """Persist a finished tour at its current version."""
    state.completed[tour.id] = max(state.completed.get(tour.id, 0), tour.version)


def record_dismissed(tour: TourLike, state: TourState) -> None:
    """Persist a skipped or closed tour at its current version."""
    state.dismissed[tour.id] = max(state.dismissed.get(tour.id, 0), tour.version)
