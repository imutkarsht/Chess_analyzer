# SPDX-License-Identifier: GPL-3.0-only
"""Background worker that extracts tactical puzzles from analyzed games."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.play.puzzles import PuzzleCorpusReport, extract_puzzles_from_games
from src.utils.logger import logger


class PuzzleCorpusWorker(QThread):
    """Load and extract multi-move tactical puzzles off the UI thread."""

    corpus_ready = pyqtSignal(object)  # emits PuzzleCorpusReport
    done = pyqtSignal()

    def __init__(
        self,
        loader: Callable[[], list[dict[str, Any]]],
        *,
        usernames: list[str],
        include_engine_games: bool = False,
        game_id: str | None = None,
        counts_loader: Callable[[], tuple[int, int]] | None = None,
        index_key: dict[str, Any] | None = None,
        progress_store=None,
        parent=None,
    ):
        super().__init__(parent)
        self._loader = loader
        self._counts_loader = counts_loader
        self._usernames = list(usernames)
        self._include_engine_games = bool(include_engine_games)
        self._game_id = game_id
        self._index_key = index_key
        self._progress_store = progress_store
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True
        self.requestInterruption()

    def _is_cancelled(self) -> bool:
        return self._cancelled or self.isInterruptionRequested()

    def run(self) -> None:
        try:
            if (
                self._game_id is None
                and self._index_key is not None
                and self._progress_store is not None
            ):
                cached = self._progress_store.load_puzzle_index(self._index_key)
                if self._is_cancelled():
                    return
                if cached is not None:
                    self.corpus_ready.emit(cached)
                    return

            games = self._loader()
            if self._is_cancelled():
                return
            total_override: int | None = None
            unanalyzed_override: int | None = None
            if self._counts_loader is not None:
                total_override, unanalyzed_override = self._counts_loader()
                if self._is_cancelled():
                    return

            report = extract_puzzles_from_games(
                games,
                usernames=self._usernames,
                include_engine_games=self._include_engine_games,
                game_id=self._game_id,
                should_cancel=self._is_cancelled,
                total_games_override=total_override,
                unanalyzed_games_override=unanalyzed_override,
            )
            if self._is_cancelled():
                return
            if (
                self._game_id is None
                and self._index_key is not None
                and self._progress_store is not None
            ):
                self._progress_store.save_puzzle_index(self._index_key, report)
            self.corpus_ready.emit(report)
        except Exception as exc:
            logger.error("PuzzleCorpusWorker failed: %s", exc, exc_info=True)
            if not self._is_cancelled():
                self.corpus_ready.emit(
                    PuzzleCorpusReport(
                        items=(),
                        total_games=0,
                        analyzed_games=0,
                        unanalyzed_games=0,
                        has_usernames=bool(self._usernames),
                        theme_counts={},
                    )
                )
        finally:
            self.done.emit()
