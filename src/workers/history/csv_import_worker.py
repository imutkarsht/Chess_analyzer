# SPDX-License-Identifier: GPL-3.0-only
"""Background CSV import for History."""

from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.storage.game_history import GameHistoryManager
from src.utils.logger import logger


class CsvImportWorker(QThread):
    """Background worker for parsing CSV files and bulk-inserting games off the UI thread."""

    imported = pyqtSignal(int, int)  # imported_count, skipped_count
    error = pyqtSignal(str)
    _CHUNK_SIZE = 200

    def __init__(self, history_manager: GameHistoryManager, file_path: str, parent=None):
        super().__init__(parent)
        self.history_manager = history_manager
        self.file_path = file_path

    def run(self):
        try:
            import csv
            import json

            max_limit = 2147483647
            try:
                csv.field_size_limit(max_limit)
            except OverflowError:
                csv.field_size_limit(50 * 1024 * 1024)

            imported_count = 0
            skipped_count = 0
            batch: list[dict] = []
            tag_updates: list[tuple[str, list[str]]] = []

            def flush() -> None:
                nonlocal imported_count, skipped_count
                inserted = self.history_manager.save_game_rows_bulk(batch)
                imported_count += inserted
                skipped_count += len(batch) - inserted
                for game_id, tags in tag_updates:
                    try:
                        self.history_manager.set_game_tags(game_id, tags)
                    except Exception as tag_exc:
                        logger.debug(
                            "Could not restore tags for %s: %s", game_id, tag_exc
                        )
                batch.clear()
                tag_updates.clear()

            with open(self.file_path, newline="", encoding="utf-8") as csvfile:
                for row in csv.DictReader(csvfile):
                    raw_tags = row.pop("tags", None)
                    if raw_tags and row.get("id"):
                        try:
                            parsed = json.loads(raw_tags)
                            if isinstance(parsed, list) and parsed:
                                tag_updates.append(
                                    (str(row["id"]), [str(t) for t in parsed])
                                )
                        except (TypeError, ValueError):
                            logger.debug(
                                "Ignoring malformed tags column for %s", row.get("id")
                            )
                    batch.append(row)
                    if len(batch) >= self._CHUNK_SIZE:
                        flush()
            if batch:
                flush()

            self.imported.emit(imported_count, skipped_count)
        except Exception as e:
            logger.error(f"Background game import failed: {e}")
            self.error.emit(str(e))


__all__ = ["CsvImportWorker"]
