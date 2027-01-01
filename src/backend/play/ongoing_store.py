# SPDX-License-Identifier: GPL-3.0-only
"""Lazy, atomic persistence for unfinished Play vs Engine sessions."""

from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from src.backend.play.models import OngoingGameSnapshot, OngoingGameSummary
from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir

MAX_ONGOING_SESSIONS = 10
SESSIONS_FILENAME = "active_play_sessions.json"


class OngoingSessionStore:
    """Store up to ``MAX_ONGOING_SESSIONS`` unfinished games outside History."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path is not None else Path(get_user_data_dir()) / SESSIONS_FILENAME

    def _read_all_raw(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Ignoring corrupt ongoing play sessions file: %s", exc)
            return []
        if not isinstance(payload, list):
            return []
        return [item for item in payload if isinstance(item, dict) and item.get("session_id")]

    def _write_all_raw(self, items: list[dict]) -> None:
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
                json.dump(items, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_path, self.path)
            temp_path = None
        except Exception as exc:
            logger.error("Failed to persist ongoing play sessions: %s", exc)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def list_summaries(self) -> list[OngoingGameSummary]:
        """Return lightweight summaries ordered newest-first without replaying moves."""
        summaries: list[OngoingGameSummary] = []
        for raw in self._read_all_raw():
            try:
                summaries.append(OngoingGameSnapshot.from_dict(raw).to_summary())
            except Exception as exc:
                logger.warning("Skipping invalid ongoing session entry: %s", exc)
        summaries.sort(key=lambda s: s.updated_at, reverse=True)
        return summaries

    def load_snapshot(self, session_id: str) -> OngoingGameSnapshot | None:
        """Load one full snapshot by ID."""
        for raw in self._read_all_raw():
            if str(raw.get("session_id")) == session_id:
                try:
                    return OngoingGameSnapshot.from_dict(raw)
                except Exception as exc:
                    logger.warning("Removing corrupt ongoing session %s: %s", session_id, exc)
                    self.delete_snapshot(session_id)
                    return None
        return None

    def save_snapshot(self, snapshot: OngoingGameSnapshot) -> None:
        """Insert or update a snapshot, enforcing ``MAX_ONGOING_SESSIONS``."""
        stamped = OngoingGameSnapshot(
            session_id=snapshot.session_id,
            setup=snapshot.setup,
            resolved_player_color=snapshot.resolved_player_color,
            moves_uci=snapshot.moves_uci,
            white_remaining_ms=snapshot.white_remaining_ms,
            black_remaining_ms=snapshot.black_remaining_ms,
            last_eval_cp=snapshot.last_eval_cp,
            last_eval_mate=snapshot.last_eval_mate,
            updated_at=snapshot.updated_at or time.time(),
        )
        items = [
            raw
            for raw in self._read_all_raw()
            if str(raw.get("session_id")) != stamped.session_id
        ]
        items.append(stamped.to_dict())
        items.sort(key=lambda r: float(r.get("updated_at") or 0.0), reverse=True)
        self._write_all_raw(items[:MAX_ONGOING_SESSIONS])

    def delete_snapshot(self, session_id: str) -> None:
        """Permanently remove an ongoing session snapshot."""
        existing = self._read_all_raw()
        remaining = [
            raw for raw in existing if str(raw.get("session_id")) != session_id
        ]
        if len(remaining) == len(existing):
            return
        if not remaining:
            self.path.unlink(missing_ok=True)
            return
        self._write_all_raw(remaining)
