"""Stable metadata for the sortable Performance Dashboard cards.

Only chart/AI cards are sortable; the five summary statistic cards are pinned
to the top of the dashboard. Keys are persisted in config, so they must remain
stable even if the display labels change.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from src.i18n import tr


@dataclass(frozen=True)
class DashboardCardSpec:
    key: str
    _title_builder: Callable[[], str]
    _description_builder: Callable[[], str]
    icon: str

    @property
    def title(self) -> str:
        return self._title_builder()

    @property
    def description(self) -> str:
        return self._description_builder()


SORTABLE_CARDS: tuple[DashboardCardSpec, ...] = (
    DashboardCardSpec(
        "accuracy_trend",
        lambda: tr("stats.card.accuracy_trend.title"),
        lambda: tr("stats.card.accuracy_trend.description"),
        "chart-line",
    ),
    DashboardCardSpec(
        "phase_performance",
        lambda: tr("stats.card.phase_performance.title"),
        lambda: tr("stats.card.phase_performance.description"),
        "layer-group",
    ),
    DashboardCardSpec(
        "ending_distribution",
        lambda: tr("stats.card.ending_distribution.title"),
        lambda: tr("stats.card.ending_distribution.description"),
        "flag-checkered",
    ),
    DashboardCardSpec(
        "move_quality",
        lambda: tr("stats.card.move_quality.title"),
        lambda: tr("stats.card.move_quality.description"),
        "star-half-alt",
    ),
    DashboardCardSpec(
        "time_management",
        lambda: tr("stats.card.time_management.title"),
        lambda: tr("stats.card.time_management.description"),
        "clock",
    ),
    DashboardCardSpec(
        "hanging_pieces",
        lambda: tr("stats.card.hanging_pieces.title"),
        lambda: tr("stats.card.hanging_pieces.description"),
        "exclamation-triangle",
    ),
    DashboardCardSpec(
        "tactical_themes",
        lambda: tr("stats.card.tactical_themes.title"),
        lambda: tr("stats.card.tactical_themes.description"),
        "bolt",
    ),
    DashboardCardSpec(
        "advantage_conversion",
        lambda: tr("stats.card.advantage_conversion.title"),
        lambda: tr("stats.card.advantage_conversion.description"),
        "chess-queen",
    ),
    DashboardCardSpec(
        "brilliancy_hall",
        lambda: tr("stats.card.brilliancy_hall.title"),
        lambda: tr("stats.card.brilliancy_hall.description"),
        "gem",
    ),
    DashboardCardSpec(
        "openings",
        lambda: tr("stats.card.openings.title"),
        lambda: tr("stats.card.openings.description"),
        "book-open",
    ),
    DashboardCardSpec(
        "ai_coach",
        lambda: tr("stats.card.ai_coach.title"),
        lambda: tr("stats.card.ai_coach.description"),
        "robot",
    ),
)

SORTABLE_BY_KEY = {spec.key: spec for spec in SORTABLE_CARDS}
DEFAULT_CARD_ORDER: tuple[str, ...] = tuple(spec.key for spec in SORTABLE_CARDS)


def normalise_card_order(stored: object) -> list[str]:
    """Return a complete, unique order using the known sortable cards.

    Unknown and duplicate keys are dropped; cards added in a future release are
    appended in registry order so saved preferences never hide a new card.
    """
    if not isinstance(stored, (list, tuple)):
        return list(DEFAULT_CARD_ORDER)

    order = [
        key
        for key in stored
        if isinstance(key, str) and key in SORTABLE_BY_KEY
    ]
    deduped = list(dict.fromkeys(order))
    deduped.extend(key for key in DEFAULT_CARD_ORDER if key not in deduped)
    return deduped
