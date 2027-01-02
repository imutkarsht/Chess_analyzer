# SPDX-License-Identifier: GPL-3.0-only
"""Atomic JSON progress store for Retry Your Mistakes (and future Puzzles)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir

PROGRESS_FILENAME = "play_progress.json"
PUZZLE_INDEX_FILENAME = "puzzle_index.json"
PUZZLE_INDEX_VERSION = 2


@dataclass(frozen=True)
class MistakeStats:
    """Summary metrics powering the Play & Learn Hub KPI strip."""

    fixed_count: int
    attempted_count: int
    first_try_count: int

    @property
    def accuracy_pct(self) -> float | None:
        if self.attempted_count <= 0:
            return None
        return (self.first_try_count / self.attempted_count) * 100.0


@dataclass(frozen=True)
class PuzzleStats:
    """Puzzle solving progress and streak metrics."""

    solved_count: int
    attempted_count: int
    first_try_count: int
    streak: int = 0
    best_streak: int = 0

    @property
    def accuracy_pct(self) -> float | None:
        if self.attempted_count <= 0:
            return None
        return (self.first_try_count / self.attempted_count) * 100.0


class PlayProgressStore:
    """Stores drill progress outside SQLite so no schema migration is needed."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else Path(get_user_data_dir()) / PROGRESS_FILENAME
        self.index_path = self.path.with_name(PUZZLE_INDEX_FILENAME)

    def _read_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"mistakes": {}, "totals": {}, "puzzles": {}, "puzzle_meta": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Ignoring corrupt play progress file: %s", exc)
            return {"mistakes": {}, "totals": {}, "puzzles": {}, "puzzle_meta": {}}
        if not isinstance(payload, dict):
            return {"mistakes": {}, "totals": {}, "puzzles": {}, "puzzle_meta": {}}
        if not isinstance(payload.get("mistakes"), dict):
            payload["mistakes"] = {}
        if not isinstance(payload.get("totals"), dict):
            payload["totals"] = {}
        if not isinstance(payload.get("puzzles"), dict):
            payload["puzzles"] = {}
        if not isinstance(payload.get("puzzle_meta"), dict):
            payload["puzzle_meta"] = {}
        return payload

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=path.parent,
                prefix=f".{path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(payload, handle)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, path)
            temp_path = None
        except Exception as exc:
            logger.error("Failed to persist %s: %s", path.name, exc)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _write_raw(self, payload: dict[str, Any]) -> None:
        self._atomic_write_json(self.path, payload)

    def record_mistake_result(
        self,
        item_key: str,
        *,
        solved: bool,
        first_try: bool,
        revealed: bool = False,
    ) -> None:
        """Persist one completed/attempted mistake outcome."""
        data = self._read_raw()
        mistakes: dict[str, dict[str, Any]] = data["mistakes"]
        prev = mistakes.get(item_key) or {}
        mistakes[item_key] = {
            "solved": bool(solved or prev.get("solved", False)),
            "first_try": bool(prev.get("first_try", first_try))
            if prev.get("attempted", False)
            else bool(first_try and solved and not revealed),
            "revealed": bool(revealed or prev.get("revealed", False)),
            "attempted": True,
            "attempts": int(prev.get("attempts", 0)) + 1,
            "updated_at": time.time(),
        }
        self._write_raw(data)

    def solved_keys(self) -> set[str]:
        """Return item keys already solved by the user."""
        mistakes: dict[str, Any] = self._read_raw().get("mistakes", {})
        return {
            key
            for key, entry in mistakes.items()
            if isinstance(entry, dict) and bool(entry.get("solved", False))
        }

    def mistake_stats(self) -> MistakeStats:
        """Aggregate solved count and first-try accuracy."""
        mistakes: dict[str, Any] = self._read_raw().get("mistakes", {})
        fixed = 0
        attempted = 0
        first_try = 0
        for entry in mistakes.values():
            if not isinstance(entry, dict):
                continue
            if entry.get("attempted"):
                attempted += 1
            if entry.get("solved"):
                fixed += 1
            if entry.get("first_try"):
                first_try += 1
        return MistakeStats(
            fixed_count=fixed,
            attempted_count=attempted,
            first_try_count=first_try,
        )

    def record_game_totals(self, totals: dict[str, int]) -> None:
        """Cache per-game total user mistake counts for Hub X/Y fixed badges."""
        if not totals:
            return
        data = self._read_raw()
        existing: dict[str, int] = data["totals"]
        changed = False
        for game_id, count in totals.items():
            gid = str(game_id or "")
            if not gid:
                continue
            val = max(0, int(count))
            if existing.get(gid) != val:
                existing[gid] = val
                changed = True
        if changed:
            self._write_raw(data)

    def game_progress_map(self) -> dict[str, dict[str, int]]:
        """Aggregate solved, revealed, attempted, and total counts per game_id."""
        raw = self._read_raw()
        mistakes: dict[str, Any] = raw.get("mistakes", {})
        totals: dict[str, Any] = raw.get("totals", {})
        by_game: dict[str, dict[str, int]] = {}
        for key, entry in mistakes.items():
            if not isinstance(entry, dict) or ":" not in str(key):
                continue
            game_id = str(key).rsplit(":", 1)[0]
            if not game_id:
                continue
            bucket = by_game.setdefault(
                game_id,
                {
                    "solved": 0,
                    "revealed": 0,
                    "attempted": 0,
                    "total": max(0, int(totals.get(game_id, 0) or 0)),
                },
            )
            if entry.get("attempted"):
                bucket["attempted"] += 1
            if entry.get("solved"):
                bucket["solved"] += 1
            if entry.get("revealed"):
                bucket["revealed"] += 1
        return by_game

    def record_puzzle_result(
        self,
        item_key: str,
        *,
        solved: bool,
        first_try: bool,
        revealed: bool = False,
        themes: Iterable[str] = (),
    ) -> None:
        """Persist one puzzle attempt outcome, streak, and live theme solved count."""
        data = self._read_raw()
        puzzles: dict[str, dict[str, Any]] = data["puzzles"]
        prev = puzzles.get(item_key) or {}
        was_solved = bool(prev.get("solved", False))
        puzzles[item_key] = {
            "solved": bool(solved or was_solved),
            "first_try": bool(prev.get("first_try", first_try))
            if prev.get("attempted", False)
            else bool(first_try and solved and not revealed),
            "revealed": bool(revealed or prev.get("revealed", False)),
            "attempted": True,
            "attempts": int(prev.get("attempts", 0)) + 1,
            "updated_at": time.time(),
        }
        meta: dict[str, Any] = data["puzzle_meta"]
        streak = int(meta.get("streak", 0) or 0)
        best = int(meta.get("best_streak", 0) or 0)
        if solved and first_try and not revealed:
            streak += 1
            best = max(best, streak)
        else:
            streak = 0
        meta["streak"] = streak
        meta["best_streak"] = best
        if solved and not was_solved and themes:
            theme_solved = meta.get("theme_solved")
            if not isinstance(theme_solved, dict):
                theme_solved = {}
                meta["theme_solved"] = theme_solved
            for theme in dict.fromkeys(str(t) for t in themes if t):
                theme_solved[theme] = max(0, int(theme_solved.get(theme, 0) or 0)) + 1
        self._write_raw(data)

    def solved_puzzle_keys(self) -> set[str]:
        """Return puzzle item keys already solved by the user."""
        puzzles: dict[str, Any] = self._read_raw().get("puzzles", {})
        return {
            key
            for key, entry in puzzles.items()
            if isinstance(entry, dict) and bool(entry.get("solved", False))
        }

    def puzzle_stats(self) -> PuzzleStats:
        """Aggregate solved count, first-try accuracy, and streak."""
        raw = self._read_raw()
        puzzles: dict[str, Any] = raw.get("puzzles", {})
        meta: dict[str, Any] = raw.get("puzzle_meta", {})
        solved = 0
        attempted = 0
        first_try = 0
        for entry in puzzles.values():
            if not isinstance(entry, dict):
                continue
            if entry.get("attempted"):
                attempted += 1
            if entry.get("solved"):
                solved += 1
            if entry.get("first_try"):
                first_try += 1
        return PuzzleStats(
            solved_count=solved,
            attempted_count=attempted,
            first_try_count=first_try,
            streak=max(0, int(meta.get("streak", 0) or 0)),
            best_streak=max(0, int(meta.get("best_streak", 0) or 0)),
        )

    def record_puzzle_theme_counts(
        self,
        theme_counts: dict[str, int],
        *,
        total_puzzles: int,
        solved_by_theme: dict[str, int] | None = None,
    ) -> None:
        """Cache exact extracted puzzle counts (and solved counts) per theme for the Hub."""
        cleaned = {
            str(k): max(0, int(v))
            for k, v in theme_counts.items()
            if str(k) and int(v) > 0
        }
        cleaned_solved = (
            {
                str(k): max(0, int(v))
                for k, v in solved_by_theme.items()
                if str(k) and int(v) > 0
            }
            if solved_by_theme is not None
            else None
        )
        total = max(0, int(total_puzzles))
        data = self._read_raw()
        meta: dict[str, Any] = data["puzzle_meta"]
        unchanged = (
            meta.get("theme_counts") == cleaned
            and int(meta.get("total_puzzles", -1) or -1) == total
            and (cleaned_solved is None or meta.get("theme_solved") == cleaned_solved)
        )
        if unchanged:
            return
        meta["theme_counts"] = cleaned
        meta["total_puzzles"] = total
        if cleaned_solved is not None:
            meta["theme_solved"] = cleaned_solved
        self._write_raw(data)

    def puzzle_theme_summary(self) -> tuple[dict[str, int], int, dict[str, int]]:
        """Return cached ``(theme_counts, total_puzzles, solved_by_theme)`` for the Hub."""
        meta: dict[str, Any] = self._read_raw().get("puzzle_meta", {})
        raw_counts = meta.get("theme_counts")
        counts = (
            {str(k): max(0, int(v)) for k, v in raw_counts.items() if int(v) > 0}
            if isinstance(raw_counts, dict)
            else {}
        )
        raw_solved = meta.get("theme_solved")
        solved = (
            {str(k): max(0, int(v)) for k, v in raw_solved.items() if int(v) > 0}
            if isinstance(raw_solved, dict)
            else {}
        )
        total = max(0, int(meta.get("total_puzzles", 0) or 0))
        return counts, total, solved

    def load_puzzle_index(self, index_key: dict[str, Any]):
        """Return cached ``PuzzleCorpusReport`` when ``index_key`` matches exactly."""
        if not self.index_path.exists():
            return None
        try:
            payload = json.loads(self.index_path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Ignoring corrupt puzzle index cache: %s", exc)
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("version") != PUZZLE_INDEX_VERSION:
            return None
        if payload.get("key") != index_key:
            return None
        raw_report = payload.get("report")
        if not isinstance(raw_report, dict):
            return None
        from src.backend.play.puzzles import PuzzleCorpusReport

        try:
            return PuzzleCorpusReport.from_dict(raw_report)
        except Exception as exc:
            logger.warning("Ignoring incompatible puzzle index cache: %s", exc)
            return None

    def save_puzzle_index(self, index_key: dict[str, Any], report) -> None:
        """Persist extracted puzzles to disk for fast subsequent opens."""
        payload = {
            "version": PUZZLE_INDEX_VERSION,
            "key": index_key,
            "report": report.to_dict(),
        }
        self._atomic_write_json(self.index_path, payload)

    def invalidate_puzzle_index(self) -> None:
        """Remove the cached puzzle index so the next open re-extracts fresh data."""
        try:
            self.index_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning("Failed to remove puzzle index cache: %s", exc)

    def clear_all(self) -> None:
        """Delete saved Retry Mistakes/Puzzles progress and puzzle index cache."""
        try:
            self.path.unlink(missing_ok=True)
            self.index_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.error("Failed to clear play progress: %s", exc)
