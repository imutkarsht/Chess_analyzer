# SPDX-License-Identifier: GPL-3.0-only
"""Background CSV import for History."""

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.storage.game_history import GameHistoryManager
from src.utils.logger import logger


class CsvImportWorker(QThread):
    """Background worker for parsing CSV files and bulk-inserting games off the UI thread."""

    finished = pyqtSignal(int, int)  # imported_count, skipped_count
    error = pyqtSignal(str)
    _CHUNK_SIZE = 200

    def __init__(self, history_manager: GameHistoryManager, file_path: str, parent=None):
        super().__init__(parent)
        self.history_manager = history_manager
        self.file_path = file_path

    def run(self):
        try:
            import csv

            max_limit = 2147483647
            try:
                csv.field_size_limit(max_limit)
            except OverflowError:
                csv.field_size_limit(50 * 1024 * 1024)

            imported_count = 0
            skipped_count = 0
            batch: list[dict] = []

            def flush() -> None:
                nonlocal imported_count, skipped_count
                inserted = self.history_manager.save_game_rows_bulk(batch)
                imported_count += inserted
                skipped_count += len(batch) - inserted
                batch.clear()

            with open(self.file_path, newline="", encoding="utf-8") as csvfile:
                for row in csv.DictReader(csvfile):
                    batch.append(row)
                    if len(batch) >= self._CHUNK_SIZE:
                        flush()
            if batch:
                flush()

            self.finished.emit(imported_count, skipped_count)
        except Exception as e:
            logger.error(f"Background game import failed: {e}")
            self.error.emit(str(e))


__all__ = ["CsvImportWorker"]
