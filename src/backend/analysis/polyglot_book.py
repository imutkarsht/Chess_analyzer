# SPDX-License-Identifier: GPL-3.0-only
"""Polyglot opening-book manager used by game analysis."""

from __future__ import annotations

import os

import chess
import chess.polyglot

from src.backend.analysis.local_book import BookResult
from src.backend.analysis.polyglot_library import (
    BookDescriptor,
    PolyglotBookService,
)
from src.utils.logger import logger


class PolyglotBookManager:
    """Per-game Polyglot book tracker with optional multi-book support."""

    def __init__(
        self,
        book_path: str | None = None,
        *,
        service: PolyglotBookService | None = None,
    ):
        self.book_path = book_path
        self.reader: chess.polyglot.MemoryMappedReader | None = None
        self._service = service
        self._count = 0
        self._exited = False
        self._exit_move: int | None = None

    def set_books(
        self,
        descriptors: list[BookDescriptor],
        lookup_mode: str = "first",
    ) -> None:
        """Replace the active library used by this tracker."""
        if self._service is not None:
            self._service.close()
        self._service = PolyglotBookService(
            descriptors, lookup_mode=lookup_mode
        )
        self.book_path = descriptors[0].path if descriptors else None

    def set_book_path(self, path: str | None):
        """Legacy single-book setter; closes any multi-book service."""
        if self.book_path == path and self._service is None:
            return
        self.close()
        self._service = None
        self.book_path = path

    def open(self) -> bool:
        """Legacy reader open for the single-path API."""
        if self._service is not None:
            return bool(self._service.books)
        if self.reader is not None:
            return True
        if not self.book_path:
            return False
        try:
            if not os.path.exists(self.book_path) or not os.path.isfile(self.book_path):
                logger.warning(f"Polyglot book path is invalid: {self.book_path}")
                return False
            self.reader = chess.polyglot.open_reader(self.book_path)
            logger.info(f"Opened Polyglot opening book: {self.book_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to open Polyglot opening book at {self.book_path}: {e}")
            self.reader = None
            return False

    def close(self):
        """Close the multi-book service and any legacy reader."""
        if self._service is not None:
            try:
                self._service.close()
            except Exception as exc:
                logger.error(f"Error closing Polyglot service: {exc}")
        if self.reader is not None:
            try:
                self.reader.close()
                logger.info("Closed Polyglot opening book reader.")
            except Exception as e:
                logger.error(f"Error closing Polyglot reader: {e}")
            finally:
                self.reader = None

    def is_available(self) -> bool:
        """Check if at least one configured book is usable."""
        if self._service is not None:
            return bool(self._service.books)
        return self.open()

    def reset(self):
        """Reset traversal state for a new game."""
        self._count = 0
        self._exited = False
        self._exit_move = None

    def process_move(
        self,
        fen_before: str,
        uci: str,
        move_number: int,
        *,
        chess960: bool = False,
    ) -> BookResult:
        """Check whether the played move is in the book from *fen_before*."""
        if self._exited:
            return BookResult(
                is_book=False,
                book_move_count=self._count,
                book_exit_move=self._exit_move,
            )

        try:
            board = chess.Board(fen_before, chess960=chess960)
            played = chess.Move.from_uci(uci)
        except (AssertionError, ValueError):
            self._exited = True
            self._exit_move = move_number
            return BookResult(
                is_book=False,
                book_move_count=self._count,
                book_exit_move=self._exit_move,
            )

        if self._service is not None:
            try:
                entries = list(self._service.probe(board).entries)
            except Exception as exc:
                logger.warning(f"Error probing Polyglot library: {exc}")
                entries = []
        else:
            if not self.open():
                self._exited = True
                self._exit_move = move_number
                return BookResult(
                    is_book=False,
                    book_move_count=self._count,
                    book_exit_move=self._exit_move,
                )
            try:
                entries = list(
                    self.reader.find_all(board, minimum_weight=1)
                )
                entries.sort(
                    key=lambda entry: (-entry.weight, entry.move.uci())
                )
            except Exception as e:
                logger.error(f"Error querying Polyglot book: {e}")
                self._exited = True
                self._exit_move = move_number
                return BookResult(
                    is_book=False,
                    book_move_count=self._count,
                    book_exit_move=self._exit_move,
                )

        candidates = [entry.move.uci() for entry in entries]
        weights = {entry.move.uci(): entry.weight for entry in entries}
        if any(entry.move == played for entry in entries):
            self._count += 1
            return BookResult(
                is_book=True,
                book_move_count=self._count,
                candidate_moves=candidates,
                candidate_weights=weights,
            )

        self._exited = True
        self._exit_move = move_number
        return BookResult(
            is_book=False,
            book_move_count=self._count,
            book_exit_move=self._exit_move,
            candidate_moves=candidates,
            candidate_weights=weights,
        )

    def __del__(self):
        self.close()
