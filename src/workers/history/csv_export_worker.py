# SPDX-License-Identifier: GPL-3.0-only
"""Background CSV export for History with atomic writes and tag round-trip."""

from __future__ import annotations

import csv
import json
import os
import tempfile
from pathlib import Path
from threading import Event

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.storage.game_history import GAME_CSV_COLUMNS, GameHistoryManager
from src.backend.storage.game_query import GameQuery
from src.utils.logger import logger


class CsvExportWorker(QThread):
    """Export filtered game history (including tags) to CSV off the UI thread."""

    exported = pyqtSignal(int)  # exported_count
    cancelled = pyqtSignal(int)  # exported_count before cancel
    error = pyqtSignal(str)

    def __init__(
        self,
        history_manager: GameHistoryManager,
        file_path: str,
        query: GameQuery | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.history_manager = history_manager
        self.file_path = file_path
        self.query = query or GameQuery()
        self._cancel_requested = Event()

    def request_cancel(self) -> None:
        self._cancel_requested.set()

    def run(self) -> None:
        temporary_path: Path | None = None
        try:
            total = self.history_manager.count_games(self.query)
            if not total:
                self.exported.emit(0)
                return

            output_path = Path(self.file_path)
            fieldnames = [*GAME_CSV_COLUMNS, "tags"]
            exported_count = 0
            with tempfile.NamedTemporaryFile(
                mode="w",
                newline="",
                encoding="utf-8",
                dir=output_path.parent,
                prefix=f".{output_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as csvfile:
                temporary_path = Path(csvfile.name)
                writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
                writer.writeheader()
                rows = self.history_manager.iter_games_for_export(self.query)
                try:
                    for game_dict in rows:
                        if self._cancel_requested.is_set() or self.isInterruptionRequested():
                            self.cancelled.emit(exported_count)
                            return
                        row = {
                            k: game_dict.get(k) if game_dict.get(k) is not None else ""
                            for k in GAME_CSV_COLUMNS
                        }
                        tags = game_dict.get("tags")
                        if tags is None and game_dict.get("id"):
                            full = self.history_manager.get_game(str(game_dict["id"]))
                            tags = full.get("tags") if full else ()
                        row["tags"] = json.dumps(list(tags or ()))
                        writer.writerow(row)
                        exported_count += 1
                finally:
                    close_iter = getattr(rows, "close", None)
                    if close_iter is not None:
                        close_iter()

            os.replace(temporary_path, output_path)
            temporary_path = None
            logger.info("Exported %d games to %s", exported_count, output_path)
            self.exported.emit(exported_count)
        except Exception as exc:
            logger.error("CSV export failed: %s", exc)
            self.error.emit(str(exc))
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)


__all__ = ["CsvExportWorker"]
