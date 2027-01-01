# SPDX-License-Identifier: GPL-3.0-only
"""Play & Learn page tour."""

from __future__ import annotations

from typing import Any

from src.config.tour.registry import Tour, TourStep
from src.constants import APP_VERSION, PAGE_PLAY
from src.gui.tour import anchors
from src.i18n import tr


def _ready(host: Any) -> bool:
    return getattr(host, "_play_view", None) is not None


TOUR = Tour(
    id="page.play",
    version=1,
    kind="page",
    title=lambda: tr("tour.page.play.title"),
    page_index=PAGE_PLAY,
    ready=_ready,
    steps=(
        TourStep(
            id="page.play.hub",
            title=lambda: tr("tour.page.play.hub.title"),
            body=lambda: tr("tour.page.play.hub.body"),
            since=APP_VERSION,
            target=anchors.play_hub,
        ),
    ),
)
