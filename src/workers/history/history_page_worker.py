# SPDX-License-Identifier: GPL-3.0-only
"""Background reads for the virtualized History list."""

from __future__ import annotations

from dataclasses import replace

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.game_query import GameCursor, GameQuery
from src.utils.logger import logger


class HistoryPageWorker(QThread):
    """Fetch and hydrate one keyset page without blocking the GUI thread."""

    page_loaded = pyqtSignal(int, object)  # request_id, GamePage[GameAnalysis]
    page_failed = pyqtSignal(int, str)

    def __init__(
        self,
        history_manager: GameHistoryManager,
        query: GameQuery,
        *,
        request_id: int = 0,
        cursor: GameCursor | None = None,
        mode: str = "first",
        anchor_id: str | None = None,
        include_total: bool = False,
        include_aux_total: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.history_manager = history_manager
        self.query = query
        self.request_id = int(request_id)
        self.cursor = cursor
        self.mode = mode
        self.anchor_id = anchor_id
        self.include_total = bool(include_total)
        self.include_aux_total = bool(include_aux_total)
        self._cancelled = False

    def cancel(self) -> None:
        """Discard the result even if SQLite has already finished reading."""
        self._cancelled = True
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return self._cancelled or self.isInterruptionRequested()

    def run(self) -> None:
        try:
            if self._is_cancelled():
                return
            page = self.history_manager.fetch_history_page(
                self.query,
                cursor=self.cursor,
                mode=self.mode,
                anchor_id=self.anchor_id,
                include_total=self.include_total,
                include_aux_total=self.include_aux_total,
            )
            if self._is_cancelled():
                return
            rows = tuple(
                self.history_manager.row_to_game_analysis(row)
                for row in page.rows
            )
            if self._is_cancelled():
                return
            self.page_loaded.emit(self.request_id, replace(page, rows=rows))
        except Exception as exc:
            logger.error("Failed to load History page: %s", exc, exc_info=True)
            if not self._is_cancelled():
                self.page_failed.emit(self.request_id, str(exc))


class HistoryRowWorker(QThread):
    """Refresh one game row off the GUI thread."""

    row_loaded = pyqtSignal(
        int, str, object, object
    )  # request_id, game_id, GameAnalysis | None, batchable_count | None
    row_failed = pyqtSignal(int, str, str)  # request_id, game_id, error

    def __init__(
        self,
        history_manager: GameHistoryManager,
        game_id: str,
        *,
        request_id: int = 0,
        include_aux_total: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.history_manager = history_manager
        self.game_id = str(game_id)
        self.request_id = int(request_id)
        self.include_aux_total = bool(include_aux_total)
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return self._cancelled or self.isInterruptionRequested()

    def run(self) -> None:
        try:
            if self._is_cancelled():
                return
            row = self.history_manager.fetch_game_row(self.game_id)
            if self._is_cancelled():
                return
            game = (
                self.history_manager.row_to_game_analysis(row) if row else None
            )
            aux_total = None
            if self.include_aux_total:
                from src.backend.storage.game_query import GameQuery

                aux_total = self.history_manager.count_games(
                    GameQuery(batchable_only=True)
                )
            if not self._is_cancelled():
                self.row_loaded.emit(
                    self.request_id, self.game_id, game, aux_total
                )
        except Exception as exc:
            logger.debug(
                "Failed to refresh History row %s: %s", self.game_id, exc
            )
            if not self._is_cancelled():
                self.row_failed.emit(self.request_id, self.game_id, str(exc))


__all__ = ["HistoryPageWorker", "HistoryRowWorker"]
