# SPDX-License-Identifier: GPL-3.0-only
"""GUI test defaults: keep unrelated tests free of auto-started tours."""

from __future__ import annotations

import pytest

_ORIG_SCHEDULE: dict[str, object] = {}


@pytest.fixture(scope="session", autouse=True)
def _no_tour_autostart(_isolated_user_data):
    """Disable scheduled tour auto-start across GUI tests by default."""
    from src.gui.main_window.tour_mixin import TourMixin

    _ORIG_SCHEDULE["fn"] = TourMixin._schedule_tour_autostart
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(
            TourMixin, "_schedule_tour_autostart", lambda self, *_a, **_kw: None
        )
        yield


@pytest.fixture
def enable_tour_autostart(monkeypatch):
    """Restore real tour auto-start scheduling for tour integration tests."""
    from src.gui.main_window.tour_mixin import TourMixin

    monkeypatch.setattr(TourMixin, "_schedule_tour_autostart", _ORIG_SCHEDULE["fn"])
