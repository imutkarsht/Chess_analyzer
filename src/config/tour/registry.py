# SPDX-License-Identifier: GPL-3.0-only
"""Qt-free tour definitions, registry, lookup, and validation."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from src.config.tour.state import is_valid_version, version_gt
from src.constants import PAGE_NAMES

TOUR_KINDS = frozenset({"page", "journey", "whats_new"})
PLACEMENTS = frozenset({"above", "below", "left", "right"})
MAX_PAGE_STEPS = 5
MAX_WHATS_NEW_STEPS = 5
METRICS_DRILLDOWN_TOUR_ID = "page.metrics_drilldown"
FIRST_ANALYSIS_JOURNEY_ID = "journey.first_analysis"
WHATS_NEW_TOUR_ID = "whats_new.release"


class TourDefinitionError(ValueError):
    """Raised when a tour definition is malformed or duplicated."""


@dataclass(frozen=True)
class TourStep:
    """One stable guided-tour step.

    ``target`` receives the window host and returns a widget, or ``None`` when
    the feature is absent. ``deprecated`` is the version in which the step was
    retired; the ID is never reused or deleted.
    """

    id: str
    title: str | Callable[[], str]
    body: str | Callable[[], str]
    since: str
    target: Callable[[Any], Any] | None = None
    placement: str | None = None
    deprecated: str | None = None
    prepare: Callable[[Any], None] | None = None
    interactive: bool = False
    action_label: str | Callable[[], str] | None = None
    action: Callable[[Any], None] | None = None
    require_action: bool = False


@dataclass(frozen=True)
class Tour:
    """One versioned tour, usually one page."""

    id: str
    version: int
    steps: tuple[TourStep, ...]
    kind: str = "page"
    title: str | Callable[[], str] = ""
    page_index: int | None = None
    ready: Callable[[Any], bool] | None = None
    deprecated: str | None = None


def resolve_tour_text(value: str | Callable[[], str] | None) -> str:
    """Resolve static or lazy localized tour copy to a string."""
    if value is None:
        return ""
    return value() if callable(value) else value


def is_retired(deprecated: str | None, app_version: str) -> bool:
    """True when a retirement version is at or before the running app version."""
    if not deprecated:
        return False
    return not version_gt(deprecated, app_version)


class TourRegistry:
    """Registry of tours keyed by permanent tour ID."""

    def __init__(self, tours: tuple[Tour, ...] = ()) -> None:
        self._tours: dict[str, Tour] = {}
        for tour in tours:
            self.register(tour)

    @classmethod
    def from_tours(cls, tours: tuple[Tour, ...]) -> TourRegistry:
        return cls(tours)

    def register(self, tour: Tour) -> None:
        if not tour.id:
            raise TourDefinitionError("Tour ID must not be empty")
        if tour.id in self._tours:
            raise TourDefinitionError(f"Duplicate tour ID: {tour.id}")
        self._tours[tour.id] = tour

    def get(self, tour_id: str) -> Tour | None:
        return self._tours.get(tour_id)

    def tours(self, kind: str | None = None) -> tuple[Tour, ...]:
        values = tuple(self._tours.values())
        if kind is None:
            return values
        return tuple(tour for tour in values if tour.kind == kind)

    def page_tour(
        self, page_index: int, *, drilldown: bool = False
    ) -> Tour | None:
        """Return the tour for a page, or the metrics drill-down variant."""
        if drilldown:
            return self.get(METRICS_DRILLDOWN_TOUR_ID)
        for tour in self.tours("page"):
            if tour.page_index == page_index:
                return tour
        return None

    def active_steps(self, tour: Tour, app_version: str) -> tuple[TourStep, ...]:
        if is_retired(tour.deprecated, app_version):
            return ()
        return tuple(
            step
            for step in tour.steps
            if not is_retired(step.deprecated, app_version)
        )

    def whats_new_steps(
        self,
        last_seen_app_version: str | None,
        app_version: str,
        seen_steps: dict[str, str] | None = None,
        *,
        include_seen: bool = False,
        limit: int = MAX_WHATS_NEW_STEPS,
    ) -> tuple[TourStep, ...]:
        """Select unseen What's New steps added since ``last_seen_app_version``."""
        if not include_seen and (
            not is_valid_version(last_seen_app_version)
            or not version_gt(app_version, last_seen_app_version)
        ):
            return ()

        seen = seen_steps or {}
        selected: list[TourStep] = []
        for tour in self.tours("whats_new"):
            for step in self.active_steps(tour, app_version):
                if version_gt(step.since, app_version):
                    continue
                if not include_seen:
                    if not version_gt(step.since, last_seen_app_version):
                        continue
                    if step.id in seen:
                        continue
                selected.append(step)
                if len(selected) >= limit:
                    return tuple(selected)
        return tuple(selected)

    def all_step_ids(self) -> tuple[str, ...]:
        return tuple(step.id for tour in self._tours.values() for step in tour.steps)

    def validate(self, app_version: str) -> list[str]:
        """Return human-readable definition errors, empty when valid."""
        errors: list[str] = []
        step_owners: dict[str, str] = {}
        page_owners: dict[int, str] = {}

        for tour in self._tours.values():
            if tour.version < 1:
                errors.append(f"{tour.id}: version must be >= 1")
            if tour.kind not in TOUR_KINDS:
                errors.append(f"{tour.id}: unknown kind {tour.kind!r}")
            if tour.deprecated and not is_valid_version(tour.deprecated):
                errors.append(f"{tour.id}: invalid deprecated version")
            if tour.kind == "page":
                if tour.page_index is None or not (
                    0 <= tour.page_index < len(PAGE_NAMES)
                ):
                    errors.append(f"{tour.id}: page_index is missing or invalid")
                elif tour.id != METRICS_DRILLDOWN_TOUR_ID:
                    previous_page_owner = page_owners.get(tour.page_index)
                    if previous_page_owner is not None:
                        errors.append(
                            f"{tour.id}: page_index {tour.page_index} "
                            f"is already used by {previous_page_owner}"
                        )
                    else:
                        page_owners[tour.page_index] = tour.id

            active = self.active_steps(tour, app_version)
            if not active:
                errors.append(f"{tour.id}: no active steps")
            if tour.kind == "page" and len(active) > MAX_PAGE_STEPS:
                errors.append(
                    f"{tour.id}: page tour has {len(active)} active steps "
                    f"(max {MAX_PAGE_STEPS})"
                )

            for step in tour.steps:
                if not step.id:
                    errors.append(f"{tour.id}: step ID must not be empty")
                    continue
                previous_owner = step_owners.get(step.id)
                if previous_owner is not None:
                    errors.append(
                        f"{tour.id}: duplicate step ID {step.id!r} "
                        f"(also in {previous_owner})"
                    )
                else:
                    step_owners[step.id] = tour.id

                if not (callable(step.title) or step.title.strip()):
                    errors.append(f"{step.id}: title must not be empty")
                if not (callable(step.body) or step.body.strip()):
                    errors.append(f"{step.id}: body must not be empty")
                if not is_valid_version(step.since):
                    errors.append(f"{step.id}: invalid since version")
                elif version_gt(step.since, app_version):
                    errors.append(
                        f"{step.id}: since {step.since} is newer than "
                        f"{app_version}"
                    )
                if step.deprecated and not is_valid_version(step.deprecated):
                    errors.append(f"{step.id}: invalid deprecated version")
                if step.placement is not None and step.placement not in PLACEMENTS:
                    errors.append(
                        f"{step.id}: invalid placement {step.placement!r}"
                    )
                if step.target is not None and not callable(step.target):
                    errors.append(f"{step.id}: target is not callable")
                if step.prepare is not None and not callable(step.prepare):
                    errors.append(f"{step.id}: prepare is not callable")
                if step.action is not None and not callable(step.action):
                    errors.append(f"{step.id}: action is not callable")

        return errors
