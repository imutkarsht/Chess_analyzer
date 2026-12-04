# SPDX-License-Identifier: GPL-3.0-only
"""Backend fixtures shared by storage and analysis tests."""

from __future__ import annotations

import pytest

from src.backend.storage.cache import AnalysisCache
from src.backend.storage.game_history import GameHistoryManager


@pytest.fixture
def history(tmp_path):
    """A real history database scoped to one test."""
    manager = GameHistoryManager(str(tmp_path / "history.db"))
    yield manager
    manager.close()


@pytest.fixture
def cache(tmp_path):
    """A real analysis cache scoped to one test."""
    instance = AnalysisCache(str(tmp_path / "cache.db"))
    yield instance
    instance.close()
