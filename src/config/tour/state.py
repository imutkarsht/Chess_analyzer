# SPDX-License-Identifier: GPL-3.0-only
"""Persisted tour state, version comparison, and legacy migration.

The state is intentionally tolerant: unknown tour IDs and unknown top-level
keys are preserved so a newer build can write state that an older build reads
and rewrites without losing data. Behaviour only consults known IDs.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Protocol

from src.config.tour.defaults import TOUR_STATE_SCHEMA

_VERSION_PART = re.compile(r"\d+")
_VERSION_FORMAT = re.compile(r"^\d+(?:\.\d+)*$")
_KNOWN_KEYS = frozenset(
    {"schema", "completed", "dismissed", "last_seen_app_version", "seen_steps"}
)
_LEGACY_BASELINE_VERSION = "2.6.0"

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
    last_seen_app_version: str | None = None
    seen_steps: dict[str, str] = field(default_factory=dict)
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialise to the ``tours`` config value, preserving unknown keys."""
        payload = dict(self.extra)
        payload["schema"] = int(self.schema)
        payload["completed"] = dict(self.completed)
        payload["dismissed"] = dict(self.dismissed)
        if self.last_seen_app_version:
            payload["last_seen_app_version"] = self.last_seen_app_version
        if self.seen_steps:
            payload["seen_steps"] = dict(self.seen_steps)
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


def _coerce_seen_steps(value: Any) -> dict[str, str]:
    if not isinstance(value, dict):
        return {}
    steps: dict[str, str] = {}
    for key, raw in value.items():
        if isinstance(key, str) and key and isinstance(raw, str) and is_valid_version(raw):
            steps[key] = raw
    return steps


def migrate_state(raw: Any) -> tuple[TourState, bool]:
    """Normalise saved state and report whether the saved shape changed."""
    if not isinstance(raw, dict):
        return TourState(), True

    schema = raw.get("schema")
    if not isinstance(schema, int) or isinstance(schema, bool) or schema < 1:
        schema = TOUR_STATE_SCHEMA

    completed = _coerce_version_map(raw.get("completed"))
    dismissed = _coerce_version_map(raw.get("dismissed"))
    raw_last_seen = raw.get("last_seen_app_version")
    last_seen = (
        raw_last_seen
        if isinstance(raw_last_seen, str) and is_valid_version(raw_last_seen)
        else None
    )
    seen_steps = _coerce_seen_steps(raw.get("seen_steps"))
    extra = {key: value for key, value in raw.items() if key not in _KNOWN_KEYS}

    state = TourState(
        schema=schema,
        completed=completed,
        dismissed=dismissed,
        last_seen_app_version=last_seen,
        seen_steps=seen_steps,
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
    if state.completed:
        state.last_seen_app_version = _LEGACY_BASELINE_VERSION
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


def record_whats_new_seen(
    state: TourState, app_version: str, step_ids: Iterable[str] = ()
) -> None:
    """Advance the seen app-version baseline and mark displayed What's New steps."""
    if is_valid_version(app_version) and (
        not state.last_seen_app_version
        or version_gt(app_version, state.last_seen_app_version)
    ):
        state.last_seen_app_version = app_version
    for step_id in step_ids:
        if step_id:
            state.seen_steps[step_id] = app_version


def is_step_seen(step_id: str, tour_version: int, state: TourState) -> bool:
    """True when ``step_id`` has been shown at ``tour_version`` or newer."""
    raw = state.seen_steps.get(step_id)
    if not raw:
        return False
    try:
        return int(raw) >= tour_version
    except ValueError:
        return False


def record_page_steps_seen(
    tour: TourLike,
    state: TourState,
    shown_step_ids: Iterable[str],
    all_step_ids: Iterable[str],
) -> bool:
    """Persist shown page steps and mark the tour complete only when all are seen."""
    for step_id in shown_step_ids:
        if step_id and not is_step_seen(step_id, tour.version, state):
            state.seen_steps[step_id] = str(tour.version)

    required = tuple(all_step_ids)
    if required and all(is_step_seen(sid, tour.version, state) for sid in required):
        record_completed(tour, state)
        return True
    return False
