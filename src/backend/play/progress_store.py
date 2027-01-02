# SPDX-License-Identifier: GPL-3.0-only
"""Atomic JSON progress store for Retry Your Mistakes (and future Puzzles)."""

from __future__ import annotations

import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir

PROGRESS_FILENAME = "play_progress.json"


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


class PlayProgressStore:
    """Stores drill progress outside SQLite so no schema migration is needed."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else Path(get_user_data_dir()) / PROGRESS_FILENAME

    def _read_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"mistakes": {}, "totals": {}}
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Ignoring corrupt play progress file: %s", exc)
            return {"mistakes": {}, "totals": {}}
        if not isinstance(payload, dict):
            return {"mistakes": {}, "totals": {}}
        if not isinstance(payload.get("mistakes"), dict):
            payload["mistakes"] = {}
        if not isinstance(payload.get("totals"), dict):
            payload["totals"] = {}
        return payload

    def _write_raw(self, payload: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temp_path = Path(handle.name)
                json.dump(payload, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
            temp_path = None
        except Exception as exc:
            logger.error("Failed to persist play progress: %s", exc)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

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
