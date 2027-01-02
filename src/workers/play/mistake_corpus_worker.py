# SPDX-License-Identifier: GPL-3.0-only
"""Background worker that extracts Retry-Your-Mistakes items off the UI thread."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.play.mistakes import (
    MistakeCorpusReport,
    extract_mistakes_from_games,
)
from src.utils.logger import logger


class MistakeCorpusWorker(QThread):
    """Load and parse analyzed games into drillable mistakes off the GUI thread."""

    corpus_ready = pyqtSignal(object)  # emits MistakeCorpusReport
    done = pyqtSignal()

    def __init__(
        self,
        loader: Callable[[], list[dict[str, Any]]],
        *,
        usernames: list[str],
        include_engine_games: bool = False,
        game_id: str | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self._loader = loader
        self._usernames = list(usernames)
        self._include_engine_games = bool(include_engine_games)
        self._game_id = game_id
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return self._cancelled or self.isInterruptionRequested()

    def run(self) -> None:
        try:
            games = self._loader()
            if self._is_cancelled():
                return
            # Extract with severity="all" and include_both_sides=True once so
            # UI filter/order toggles stay pure O(N) in-memory operations.
            report = extract_mistakes_from_games(
                games,
                usernames=self._usernames,
                severity="all",
                order="worst",
                include_engine_games=self._include_engine_games,
                include_both_sides=True,
                game_id=self._game_id,
            )
            if self._is_cancelled():
                return
            self.corpus_ready.emit(report)
        except Exception as exc:
            logger.error("MistakeCorpusWorker failed: %s", exc, exc_info=True)
            if not self._is_cancelled():
                self.corpus_ready.emit(
                    MistakeCorpusReport(
                        items=(),
                        total_games=0,
                        analyzed_games=0,
                        unanalyzed_games=0,
                        has_usernames=bool(self._usernames),
                        available_by_severity={
                            "Blunder": 0,
                            "Mistake": 0,
                            "Miss": 0,
                            "Inaccuracy": 0,
                        },
                    )
                )
        finally:
            self.done.emit()
