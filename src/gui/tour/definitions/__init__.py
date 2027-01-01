# SPDX-License-Identifier: GPL-3.0-only
"""Central page-tour catalogue.

Adding a page tour means adding one module here and appending its ``TOUR``.
The registry validates IDs, lengths, versions, and page indexes at startup.
"""

from __future__ import annotations

from src.config.tour.registry import Tour, TourDefinitionError, TourRegistry
from src.constants import APP_VERSION
from src.gui.tour.definitions.journey_first_analysis import (
    TOUR as FIRST_ANALYSIS_JOURNEY,
)
from src.gui.tour.definitions.page_analyze import TOUR as ANALYZE_TOUR
from src.gui.tour.definitions.page_explore import TOUR as EXPLORE_TOUR
from src.gui.tour.definitions.page_history import TOUR as HISTORY_TOUR
from src.gui.tour.definitions.page_metrics import TOUR as METRICS_TOUR
from src.gui.tour.definitions.page_metrics_drilldown import (
    TOUR as METRICS_DRILLDOWN_TOUR,
)
from src.gui.tour.definitions.page_play import TOUR as PLAY_TOUR
from src.gui.tour.definitions.page_settings import TOUR as SETTINGS_TOUR
from src.gui.tour.definitions.whats_new import TOUR as WHATS_NEW_TOUR

TOURS: tuple[Tour, ...] = (
    ANALYZE_TOUR,
    EXPLORE_TOUR,
    HISTORY_TOUR,
    METRICS_TOUR,
    METRICS_DRILLDOWN_TOUR,
    PLAY_TOUR,
    SETTINGS_TOUR,
    FIRST_ANALYSIS_JOURNEY,
    WHATS_NEW_TOUR,
)


def build_registry(
    *, strict: bool = True, app_version: str = APP_VERSION
) -> TourRegistry:
    """Build and validate the real tour catalogue.

    ``strict`` is for tests and development: a definition error raises instead
    of silently shipping a broken tour.
    """
    registry = TourRegistry(TOURS)
    errors = registry.validate(app_version)
    if errors and strict:
        raise TourDefinitionError("\n".join(errors))
    return registry


__all__ = ["TOURS", "build_registry"]
