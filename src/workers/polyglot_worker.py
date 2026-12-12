# SPDX-License-Identifier: GPL-3.0-only
"""Background scanner for Polyglot book statistics."""

from __future__ import annotations

import multiprocessing
import queue
import time
from pathlib import Path

import chess.polyglot
from PyQt6.QtCore import QThread, pyqtSignal

from src.backend.analysis.polyglot_build import (
    BookBuildOptions,
    build_book_process_entry,
)
from src.backend.analysis.polyglot_library import BookScanStats


class PolyglotBookStatsWorker(QThread):
    """Scan a book once without blocking the UI thread."""

    progress = pyqtSignal(int, int)
    finished_stats = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, path: str, parent=None) -> None:
        super().__init__(parent)
        self._path = path
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        started = time.perf_counter()
        try:
            with chess.polyglot.open_reader(self._path) as reader:
                total = len(reader)
                unique_positions = 0
                unique_moves: set[int] = set()
                zero_weight = 0
                learn_entries = 0
                max_branching = 0
                current_key = None
                branching = 0

                for index, entry in enumerate(reader):
                    if self._cancelled:
                        return
                    if entry.key != current_key:
                        max_branching = max(max_branching, branching)
                        current_key = entry.key
                        branching = 0
                        unique_positions += 1
                    branching += 1
                    unique_moves.add(entry.raw_move)
                    if entry.weight == 0:
                        zero_weight += 1
                    if entry.learn:
                        learn_entries += 1
                    if index and index % 10000 == 0:
                        self.progress.emit(index, total)

                max_branching = max(max_branching, branching)
                if self._cancelled:
                    return
                self.finished_stats.emit(
                    BookScanStats(
                        records=total,
                        unique_positions=unique_positions,
                        unique_moves=len(unique_moves),
                        zero_weight_entries=zero_weight,
                        learn_entries=learn_entries,
                        max_branching=max_branching,
                        file_size=Path(self._path).stat().st_size,
                        duration=time.perf_counter() - started,
                    )
                )
        except (OSError, ValueError) as exc:
            if not self._cancelled:
                self.failed.emit(str(exc))


class PolyglotBookBuildWorker(QThread):
    """Compile a PGN file in a child process so the UI stays responsive."""

    progress = pyqtSignal(int, int, int)
    finished_build = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(
        self,
        pgn_path: str,
        output_path: str,
        options: BookBuildOptions,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._pgn_path = pgn_path
        self._output_path = output_path
        self._options = options
        self._cancelled = False
        self._context = multiprocessing.get_context("spawn")
        self._cancel_event = self._context.Event()

    def cancel(self) -> None:
        self._cancelled = True
        self._cancel_event.set()

    def run(self) -> None:
        progress_queue = self._context.Queue(maxsize=256)
        process = self._context.Process(
            target=build_book_process_entry,
            args=(
                self._pgn_path,
                self._output_path,
                self._options,
                progress_queue,
                self._cancel_event,
            ),
            daemon=True,
        )
        process.start()
        last_emit = 0.0
        completed = False
        cancelled_emitted = False
        try:
            while True:
                if self._cancelled:
                    self._cancel_event.set()
                try:
                    message = progress_queue.get(timeout=0.05)
                except queue.Empty:
                    if not process.is_alive():
                        break
                    continue
                except (EOFError, OSError):
                    break

                kind = message[0]
                if kind == "progress":
                    _, current, total, games = message
                    now = time.monotonic()
                    if now - last_emit >= 0.1:
                        last_emit = now
                        self.progress.emit(current, total, games)
                elif kind == "done":
                    completed = True
                    if not self._cancelled:
                        self.finished_build.emit(message[1])
                    break
                elif kind == "error":
                    completed = True
                    if not self._cancelled:
                        self.failed.emit(message[1])
                    break
                elif kind == "cancelled":
                    completed = True
                    self.cancelled.emit()
                    cancelled_emitted = True
                    break
        finally:
            process.join(1.0)
            if process.is_alive():
                process.terminate()
                process.join(2.0)
            progress_queue.close()
            progress_queue.join_thread()
            if self._cancelled and not cancelled_emitted:
                self.cancelled.emit()
            elif not completed:
                self.failed.emit("Build process exited unexpectedly.")
