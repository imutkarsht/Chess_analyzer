# SPDX-License-Identifier: GPL-3.0-only
"""Multi-book Polyglot opening-book probing without Qt dependencies."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import chess
import chess.polyglot

from src.utils.logger import logger


@dataclass(frozen=True)
class BookDescriptor:
    """One configured Polyglot book. List order is priority order."""

    id: str
    name: str
    path: str
    enabled: bool = True


@dataclass(frozen=True)
class BookMove:
    """One normalized move from a book probe."""

    move: chess.Move
    san: str
    weight: int
    share: float
    learn: int
    sources: tuple[str, ...]


@dataclass(frozen=True)
class BookProbe:
    """All normalized moves for one position."""

    entries: tuple[BookMove, ...]
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class BookScanStats:
    """Whole-file statistics produced by the background scanner."""

    records: int
    unique_positions: int
    unique_moves: int
    zero_weight_entries: int
    learn_entries: int
    max_branching: int
    file_size: int
    duration: float


def make_book_descriptor(
    name: str, path: str, *, enabled: bool = True
) -> BookDescriptor:
    """Build a stable descriptor for a book path."""
    normalized = str(Path(path).expanduser())
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:12]
    fallback_name = Path(normalized).stem or "Polyglot Book"
    return BookDescriptor(
        id=f"book-{digest}",
        name=name.strip() or fallback_name,
        path=normalized,
        enabled=bool(enabled),
    )


def descriptors_from_config(config_manager) -> list[BookDescriptor]:
    """Build book descriptors from ConfigManager without importing GUI code."""
    raw_books = getattr(config_manager, "polyglot_books", [])
    descriptors: list[BookDescriptor] = []
    seen_paths: set[str] = set()

    for item in raw_books if isinstance(raw_books, list) else []:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path", "") or "").strip()
        if not path:
            continue
        normalized = str(Path(path).expanduser())
        if normalized in seen_paths:
            continue
        seen_paths.add(normalized)
        descriptor = make_book_descriptor(
            str(item.get("name", "") or ""),
            normalized,
            enabled=bool(item.get("enabled", True)),
        )
        configured_id = str(item.get("id", "") or "").strip()
        if configured_id:
            descriptor = BookDescriptor(
                id=configured_id,
                name=descriptor.name,
                path=descriptor.path,
                enabled=descriptor.enabled,
            )
        descriptors.append(descriptor)

    legacy_path = str(getattr(config_manager, "polyglot_book_path", "") or "").strip()
    if not descriptors and legacy_path:
        descriptors.append(make_book_descriptor(Path(legacy_path).stem, legacy_path))

    return descriptors


class PolyglotBookService:
    """Probe one or more Polyglot books with first-match or merge semantics.

    Each consumer owns its own service instance. Readers are memory-mapped and
    must not be shared between the Explorer and analyzer worker threads.
    """

    def __init__(
        self,
        books: list[BookDescriptor],
        *,
        lookup_mode: str = "first",
    ) -> None:
        self._books = list(books)
        self.lookup_mode = "merge" if lookup_mode == "merge" else "first"
        self._readers: dict[str, chess.polyglot.MemoryMappedReader] = {}
        self._signatures: dict[str, tuple[int, int]] = {}

    @property
    def books(self) -> tuple[BookDescriptor, ...]:
        return tuple(self._books)

    def close(self) -> None:
        for path in list(self._readers):
            self._close_path(path)
        self._readers.clear()
        self._signatures.clear()

    def _close_path(self, path: str) -> None:
        reader = self._readers.pop(path, None)
        self._signatures.pop(path, None)
        if reader is None:
            return
        try:
            reader.close()
        except Exception as exc:
            logger.debug(f"Failed to close Polyglot reader {path!r}: {exc}")

    def _reader_for(
        self, descriptor: BookDescriptor
    ) -> chess.polyglot.MemoryMappedReader | None:
        path = Path(descriptor.path)
        try:
            stat = path.stat()
        except OSError:
            self._close_path(descriptor.path)
            return None

        signature = (stat.st_mtime_ns, stat.st_size)
        reader = self._readers.get(descriptor.path)
        if reader is not None and self._signatures.get(descriptor.path) == signature:
            return reader

        self._close_path(descriptor.path)
        try:
            reader = chess.polyglot.open_reader(str(path))
        except (OSError, ValueError) as exc:
            logger.warning(f"Cannot open Polyglot book {descriptor.path!r}: {exc}")
            return None

        self._readers[descriptor.path] = reader
        self._signatures[descriptor.path] = signature
        return reader

    def record_count(self, book_id: str) -> int | None:
        """Return the 16-byte record count for one book without scanning."""
        descriptor = next(
            (book for book in self._books if book.id == book_id), None
        )
        if descriptor is None:
            return None
        reader = self._reader_for(descriptor)
        return len(reader) if reader is not None else None

    def probe(
        self,
        board: chess.Board,
        *,
        book_id: str | None = None,
        policy: str | None = None,
        minimum_weight: int = 1,
    ) -> BookProbe:
        """Return normalized moves for *board* using first-match or merge."""
        selected = self._select_books(book_id)
        if not selected:
            return BookProbe((), ())

        mode = policy or self.lookup_mode
        if mode == "merge":
            return self._probe_merged(board, selected, minimum_weight)
        return self._probe_first(board, selected, minimum_weight)

    def _select_books(self, book_id: str | None) -> list[BookDescriptor]:
        if book_id:
            return [book for book in self._books if book.id == book_id]
        return [book for book in self._books if book.enabled]

    def _entries_for(
        self,
        descriptor: BookDescriptor,
        board: chess.Board,
        minimum_weight: int,
    ) -> list[chess.polyglot.Entry]:
        reader = self._reader_for(descriptor)
        if reader is None:
            return []
        try:
            entries = list(
                reader.find_all(board, minimum_weight=minimum_weight)
            )
        except (OSError, ValueError) as exc:
            logger.warning(
                f"Failed to probe Polyglot book {descriptor.path!r}: {exc}"
            )
            return []
        entries.sort(key=lambda entry: (-entry.weight, entry.move.uci()))
        return entries

    @staticmethod
    def _book_moves(
        board: chess.Board,
        entries: list[chess.polyglot.Entry],
        source_id: str,
    ) -> list[BookMove]:
        total = sum(entry.weight for entry in entries)
        moves: list[BookMove] = []
        for entry in entries:
            try:
                san = board.san(entry.move)
            except ValueError:
                san = entry.move.uci()
            moves.append(
                BookMove(
                    move=entry.move,
                    san=san,
                    weight=entry.weight,
                    share=(entry.weight / total) if total else 0.0,
                    learn=entry.learn,
                    sources=(source_id,),
                )
            )
        return moves

    def _probe_first(
        self,
        board: chess.Board,
        books: list[BookDescriptor],
        minimum_weight: int,
    ) -> BookProbe:
        for descriptor in books:
            entries = self._entries_for(descriptor, board, minimum_weight)
            if entries:
                return BookProbe(
                    tuple(self._book_moves(board, entries, descriptor.id)),
                    (descriptor.id,),
                )
        return BookProbe((), ())

    def _probe_merged(
        self,
        board: chess.Board,
        books: list[BookDescriptor],
        minimum_weight: int,
    ) -> BookProbe:
        aggregate: dict[str, dict] = {}
        sources: list[str] = []

        for descriptor in books:
            entries = self._entries_for(descriptor, board, minimum_weight)
            if not entries:
                continue
            sources.append(descriptor.id)
            total = sum(entry.weight for entry in entries)
            if not total:
                continue
            for entry in entries:
                key = entry.move.uci()
                bucket = aggregate.setdefault(
                    key,
                    {
                        "move": entry.move,
                        "weight": 0,
                        "share_sum": 0.0,
                        "learn": 0,
                        "sources": [],
                    },
                )
                bucket["weight"] += entry.weight
                bucket["share_sum"] += entry.weight / total
                bucket["learn"] = max(bucket["learn"], entry.learn)
                bucket["sources"].append(descriptor.id)

        if not aggregate or not sources:
            return BookProbe((), ())

        moves: list[BookMove] = []
        for bucket in aggregate.values():
            try:
                san = board.san(bucket["move"])
            except ValueError:
                san = bucket["move"].uci()
            moves.append(
                BookMove(
                    move=bucket["move"],
                    san=san,
                    weight=bucket["weight"],
                    share=bucket["share_sum"] / len(sources),
                    learn=bucket["learn"],
                    sources=tuple(dict.fromkeys(bucket["sources"])),
                )
            )
        moves.sort(key=lambda item: (-item.share, item.san))
        return BookProbe(tuple(moves), tuple(sources))
