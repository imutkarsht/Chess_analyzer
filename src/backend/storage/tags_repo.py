# SPDX-License-Identifier: GPL-3.0-only
"""User-defined game tags and their game associations."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable
from dataclasses import dataclass

from src.backend.storage.db_connection import get_db_connection
from src.utils.logger import logger

MAX_TAG_LENGTH = 40
MAX_TAGS_PER_GAME = 3


def normalize_tag_name(name: object) -> str:
    """Return a clean display name, or an empty string when invalid."""
    text = " ".join(str(name or "").strip().lstrip("#").split())
    return text[:MAX_TAG_LENGTH] if text else ""


def _dedupe_tags(names: Iterable[object]) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in names:
        for piece in str(raw or "").split(","):
            name = normalize_tag_name(piece)
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            result.append(name)
    return tuple(result)


def attach_tags(conn: sqlite3.Connection, rows: list[dict]) -> None:
    """Attach ``row['tags']`` to light game rows in one query per page."""
    if not rows:
        return
    ids = [str(row["id"]) for row in rows if row.get("id") is not None]
    mapping: dict[str, list[str]] = {game_id: [] for game_id in ids}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        placeholders = ", ".join("?" for _ in chunk)
        query = (
            "SELECT gt.game_id, t.name FROM game_tags gt "
            "JOIN tags t ON t.id = gt.tag_id "
            f"WHERE gt.game_id IN ({placeholders}) "
            "ORDER BY t.name COLLATE NOCASE"
        )
        for game_id, name in conn.execute(query, chunk).fetchall():
            mapping.setdefault(str(game_id), []).append(str(name))
    for row in rows:
        row["tags"] = tuple(mapping.get(str(row.get("id")), ()))


@dataclass(frozen=True)
class TagDeleteResult:
    deleted: bool
    name: str = ""


class TagsRepo:
    """Persistence for tags and game tag assignments."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    def _get_connection(self):
        return get_db_connection(self.db_path)

    def list_tags(self) -> list[dict]:
        """Return all tags with usage counts, ordered by display name."""
        query = (
            "SELECT t.name, COUNT(gt.game_id) AS usage_count "
            "FROM tags t LEFT JOIN game_tags gt ON gt.tag_id = t.id "
            "GROUP BY t.id, t.name ORDER BY t.name COLLATE NOCASE"
        )
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                return [dict(row) for row in conn.execute(query).fetchall()]
        except Exception as exc:
            logger.error("Failed to list tags: %s", exc)
            return []

    def create_tag(self, name: str) -> str:
        """Create a reusable tag without assigning it to a game."""
        clean = normalize_tag_name(name)
        if not clean:
            return ""
        try:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT name FROM tags WHERE name = ? COLLATE NOCASE",
                    (clean,),
                ).fetchone()
                if row is not None:
                    return str(row[0])
                conn.execute(
                    "INSERT INTO tags(name, created_at) VALUES (?, ?)",
                    (clean, time.time()),
                )
                conn.commit()
                return clean
        except Exception as exc:
            logger.error("Failed to create tag %s: %s", clean, exc)
            return ""

    def set_game_tags(self, game_id: str, tag_names: Iterable[object]) -> bool:
        """Replace one game's tags (max 3); unknown names are created."""
        names = _dedupe_tags(tag_names)[:MAX_TAGS_PER_GAME]
        try:
            with self._get_connection() as conn:
                exists = conn.execute(
                    "SELECT 1 FROM games WHERE id = ?", (str(game_id),)
                ).fetchone()
                if exists is None:
                    return False
                tag_ids: list[int] = []
                for name in names:
                    row = conn.execute(
                        "SELECT id FROM tags WHERE name = ? COLLATE NOCASE",
                        (name,),
                    ).fetchone()
                    if row is not None:
                        tag_ids.append(int(row[0]))
                    else:
                        cursor = conn.execute(
                            "INSERT INTO tags(name, created_at) VALUES (?, ?)",
                            (name, time.time()),
                        )
                        tag_ids.append(int(cursor.lastrowid))
                conn.execute(
                    "DELETE FROM game_tags WHERE game_id = ?", (str(game_id),)
                )
                conn.executemany(
                    "INSERT OR IGNORE INTO game_tags(game_id, tag_id) VALUES (?, ?)",
                    [(str(game_id), tag_id) for tag_id in tag_ids],
                )
                conn.commit()
                return True
        except Exception as exc:
            logger.error("Failed to save tags for %s: %s", game_id, exc)
            return False

    def delete_tag(self, name: str) -> TagDeleteResult:
        """Delete a tag and all its game links in one transaction."""
        clean = normalize_tag_name(name)
        if not clean:
            return TagDeleteResult(False)
        try:
            with self._get_connection() as conn:
                row = conn.execute(
                    "SELECT id, name FROM tags WHERE name = ? COLLATE NOCASE",
                    (clean,),
                ).fetchone()
                if row is None:
                    return TagDeleteResult(False, clean)
                tag_id = int(row[0])
                canonical = str(row[1])
                conn.execute(
                    "DELETE FROM game_tags WHERE tag_id = ?", (tag_id,)
                )
                conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
                conn.commit()
                return TagDeleteResult(True, canonical)
        except Exception as exc:
            logger.error("Failed to delete tag %s: %s", clean, exc)
            return TagDeleteResult(False, clean)


__all__ = [
    "MAX_TAGS_PER_GAME",
    "TagDeleteResult",
    "TagsRepo",
    "attach_tags",
    "normalize_tag_name",
]
