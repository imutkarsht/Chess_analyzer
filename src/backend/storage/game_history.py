"""
Unified storage facade for chess game history, API cache, and explorer responses.
Maintains 100% backward-compatible public & private API while delegating to focused repos.
"""

import os
import sqlite3
from collections.abc import Iterator
from typing import Any

from src.backend.models.analysis_batch import AnalysisBatch, AnalysisBatchItem
from src.backend.storage import migrations
from src.backend.storage.analysis_batch_repo import AnalysisBatchRepo
from src.backend.storage.api_cache_repo import ApiCacheRepo
from src.backend.storage.db_connection import get_db_connection
from src.backend.storage.explorer_cache_repo import ExplorerCacheRepo
from src.backend.storage.game_query import GameCursor, GamePage, GameQuery
from src.backend.storage.games_repo import GamesRepo
from src.backend.storage.models import GameAnalysis
from src.backend.storage.profile_cache_repo import (
    CachedProfile,
    ProfileCacheRepo,
)
from src.backend.storage.schema_constants import (
    CURRENT_SCHEMA_VERSION,
    DATA_TABLES,
    EXPLORER_CACHE_TTL_SECONDS,
    GAME_COLUMNS,
    GAME_CSV_COLUMNS,
    LIGHT_GAME_COLUMNS,
)
from src.backend.storage.tags_repo import TagDeleteResult, TagsRepo
from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir

# Re-exports for backwards compatibility
__all__ = [
    "CURRENT_SCHEMA_VERSION",
    "EXPLORER_CACHE_TTL_SECONDS",
    "GAME_COLUMNS",
    "GAME_CSV_COLUMNS",
    "LIGHT_GAME_COLUMNS",
    "GameHistoryManager",
]


class GameHistoryManager:
    """
    Unified manager facade for games history, API caching, and opening explorer persistence.
    Internally delegates to GamesRepo, ApiCacheRepo, ExplorerCacheRepo, and migrations.
    """

    def __init__(self, db_path: str | None = None):
        if db_path is None:
            self.db_path = os.path.join(get_user_data_dir(), "analysis_cache.db")
        else:
            self.db_path = db_path

        self._games_repo = GamesRepo(self.db_path)
        self._batch_repo = AnalysisBatchRepo(self.db_path)
        self._api_cache_repo = ApiCacheRepo(self.db_path)
        self._explorer_cache_repo = ExplorerCacheRepo(self.db_path)
        self._profile_cache_repo = ProfileCacheRepo(self.db_path)
        self._tags_repo = TagsRepo(self.db_path)

        self._init_db()

    def _get_connection(self):
        """Context manager guaranteeing connection closure with unified performance pragmas."""
        return get_db_connection(self.db_path)

    def checkpoint(self) -> None:
        """Executes a WAL checkpoint to truncate sidecar WAL/SHM files into the main DB file."""
        try:
            with self._get_connection() as conn:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            logger.debug("Database WAL checkpoint (TRUNCATE) completed.")
        except Exception as e:
            logger.debug("Failed to execute WAL checkpoint: %s", e)

    def vacuum(self) -> None:
        """Reclaims unused disk space from deleted rows."""
        try:
            with self._get_connection() as conn:
                conn.execute("VACUUM")
            logger.info("Database vacuum completed.")
        except Exception as e:
            logger.error("Database vacuum failed: %s", e)

    def close(self) -> None:
        """Closes any active database resources and checkpoints WAL."""
        self.checkpoint()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()

    def _init_db(self) -> None:
        """Initializes tables, schema migrations, and prunes expired explorer cache entries."""
        migrations.init_db(self.db_path)
        self.prune_explorer_cache()

    # --- Games Repository Methods ---

    def save_game(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        force_overwrite: bool = False,
    ) -> None:
        """Saves a completed or partial game analysis to the history."""
        self._games_repo.save_game(game_analysis, pgn_content, force_overwrite=force_overwrite)

    def save_ai_summary(self, game_id: str, text: str) -> None:
        """Stores the generated full-game AI report so it survives reloading."""
        self._games_repo.save_ai_summary(game_id, text)

    def save_games_bulk(self, items: list[Any], force_overwrite: bool = False) -> int:
        """Saves multiple game analyses or game dictionaries inside a single transaction."""
        return self._games_repo.save_games_bulk(items, force_overwrite=force_overwrite)

    def save_game_rows_bulk(self, rows: list[dict[str, Any]]) -> int:
        """Insert CSV rows in one statement, preserving existing games."""
        return self._games_repo.save_game_rows_bulk(rows)

    def save_unanalyzed_games_bulk(
        self, games: list[GameAnalysis]
    ) -> tuple[int, int]:
        """Insert unanalyzed game stubs without overwriting existing rows."""
        return self._games_repo.save_unanalyzed_games_bulk(games)

    def get_all_game_ids(self) -> set[str]:
        """Returns a set of all game IDs currently in the database."""
        return self._games_repo.get_all_game_ids()

    def get_game_identity_keys(self) -> set[tuple[str, str, str, str]]:
        """Cheap date/players/result keys used by import pickers."""
        return self._games_repo.get_game_identity_keys()

    def get_all_games(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Returns a list of all games (metadata + summary) sorted by timestamp desc."""
        return self._games_repo.get_all_games(limit=limit)

    def get_puzzle_corpus_signature(self) -> tuple[int, int, int, int, float, int]:
        """Fast DB signature used to validate cached puzzle indexes."""
        return self._games_repo.get_puzzle_corpus_signature()

    def get_games_for_puzzles(
        self,
        *,
        game_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Returns analyzed rows with only the columns needed to extract puzzles."""
        return self._games_repo.get_games_for_puzzles(game_id=game_id)

    def get_game_summaries(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Returns lightweight game projections (excluding heavy pgn and moves_json)."""
        return self._games_repo.get_game_summaries(limit=limit)

    def count_games(self, query: GameQuery) -> int:
        """Returns how many games match ``query`` (filters only, no paging)."""
        return self._games_repo.count_games(query)

    def fetch_games_page(self, query: GameQuery) -> list[dict[str, Any]]:
        """Returns one page of light game rows for the history list."""
        return self._games_repo.fetch_games_page(query)

    def fetch_history_page(
        self,
        query: GameQuery,
        *,
        cursor: GameCursor | None = None,
        mode: str = "first",
        anchor_id: str | None = None,
        include_total: bool = False,
        include_aux_total: bool = False,
    ) -> GamePage:
        """Returns one keyset-paginated page for the virtualized history list."""
        return self._games_repo.fetch_history_page(
            query,
            cursor=cursor,
            mode=mode,
            anchor_id=anchor_id,
            include_total=include_total,
            include_aux_total=include_aux_total,
        )

    def iter_games_for_export(
        self, query: GameQuery, batch_size: int = 100
    ) -> Iterator[dict[str, Any]]:
        """Yields filtered full game rows in bounded batches for file exports."""
        return self._games_repo.iter_games_for_export(query, batch_size)

    def fetch_game_row(self, game_id: str) -> dict[str, Any] | None:
        """Returns the light row for a single game, for in-place list updates."""
        return self._games_repo.fetch_game_row(game_id)

    def fetch_game_rows_by_ids(self, game_ids: list[str]) -> list[dict[str, Any]]:
        """Return light rows for selected games in caller order."""
        return self._games_repo.fetch_game_rows_by_ids(game_ids)

    def get_game_analysis_status(self, game_id: str) -> str | None:
        """Return the persisted analysis status, falling back for legacy rows."""
        row = self.fetch_game_row(game_id)
        if row is None:
            return None
        status = row.get("analysis_status")
        if status:
            return str(status)
        game = self.get_game_analysis(game_id)
        return game.status if game else None

    # --- Batch analysis queue methods ---

    def save_analysis_batch(self, batch: AnalysisBatch) -> AnalysisBatch:
        """Replace the persisted queue with ``batch``."""
        return self._batch_repo.save(batch)

    def get_analysis_batch(self) -> AnalysisBatch | None:
        """Return the one persisted queue, if any."""
        return self._batch_repo.load()

    def set_analysis_batch_state(self, state: str) -> None:
        self._batch_repo.set_state(state)

    def set_analysis_batch_elapsed(self, seconds: float) -> None:
        self._batch_repo.set_elapsed_seconds(seconds)

    def save_analysis_batch_items(self, items: list[AnalysisBatchItem]) -> None:
        self._batch_repo.save_items(items)

    def update_analysis_batch_items(self, items: list[AnalysisBatchItem]) -> None:
        self._batch_repo.update_items(items)

    def set_analysis_batch_item_outcome(
        self, game_id: str, outcome: str, error: str | None = None
    ) -> None:
        self._batch_repo.set_item_outcome(game_id, outcome, error)

    def delete_analysis_batch(self) -> None:
        self._batch_repo.delete()

    def remove_analysis_batch_item(self, game_id: str) -> None:
        self._batch_repo.remove_item(game_id)

    def reorder_analysis_batch_items(
        self, game_ids: list[str], active_game_id: str | None = None
    ) -> bool:
        return self._batch_repo.reorder_pending(game_ids, active_game_id)

    def pause_interrupted_analysis_batch(self) -> bool:
        """Recover a queue left running by a crash or forced shutdown."""
        return self._batch_repo.pause_if_running()

    def get_games_for_users(
        self,
        usernames: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Returns games where either white or black player matches one of the usernames."""
        return self._games_repo.get_games_for_users(usernames, limit=limit)

    def get_games_for_stats(
        self,
        usernames: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Retrieves light user rows with summaries for statistics aggregation."""
        return self._games_repo.get_games_for_stats(usernames, limit=limit)

    def set_favorite(self, game_id: str, favorite: bool) -> bool:
        """Persist one game's favorite toggle."""
        return self._games_repo.set_favorite(game_id, favorite)

    def list_tags(self) -> list[dict[str, Any]]:
        """Return all tags with usage counts."""
        return self._tags_repo.list_tags()

    def create_tag(self, name: str) -> str:
        """Create a reusable tag without assigning it to a game."""
        return self._tags_repo.create_tag(name)

    def set_game_tags(self, game_id: str, tag_names) -> bool:
        """Replace all tags on one game; unknown names are created."""
        return self._tags_repo.set_game_tags(game_id, tag_names)

    def delete_tag(self, name: str) -> TagDeleteResult:
        """Delete one tag and all of its game associations."""
        return self._tags_repo.delete_tag(name)

    def delete_game(self, game_id: str) -> None:
        """Deletes a game from history."""
        self._games_repo.delete_game(game_id)

    def get_game(self, game_id: str) -> dict[str, Any] | None:
        """Retrieves a single game record."""
        return self._games_repo.get_game(game_id)

    def get_game_analysis(self, game_id: str) -> GameAnalysis | None:
        """Retrieves a single game record as a fully-hydrated GameAnalysis object."""
        return self._games_repo.get_game_analysis(game_id)

    def row_to_game_analysis(
        self, g_dict: dict[str, Any], *, for_export: bool = False
    ) -> GameAnalysis:
        """Hydrates a GameAnalysis object from a database row dictionary."""
        return self._games_repo.row_to_game_analysis(g_dict, for_export=for_export)

    _row_to_game_analysis = row_to_game_analysis

    def game_exists(self, game_id: str) -> bool:
        """Checks if a game with the given ID already exists."""
        return self._games_repo.game_exists(game_id)

    def clear_history(self) -> None:
        """Clears all games from history and reclaims disk space via VACUUM."""
        self._games_repo.clear_history()

    def _prepare_game_analysis_row(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        return self._games_repo._prepare_game_analysis_row(
            game_analysis, pgn_content, timestamp=timestamp
        )

    def _prepare_game_analysis_params(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        timestamp: float | None = None,
    ) -> tuple:
        return self._games_repo._prepare_game_analysis_params(
            game_analysis, pgn_content, timestamp=timestamp
        )

    def _prepare_game_dict_row(self, d: dict[str, Any]) -> dict[str, Any]:
        return self._games_repo._prepare_game_dict_row(d)

    def _prepare_game_dict_params(self, d: dict[str, Any]) -> tuple:
        return self._games_repo._prepare_game_dict_params(d)

    @staticmethod
    def _row_to_legacy_tuple(row: dict[str, Any]) -> tuple:
        return GamesRepo._row_to_legacy_tuple(row)

    # --- API Cache Methods ---

    def save_cached_game(self, info: Any) -> None:
        """Saves a single GameInfo to the api_game_cache table."""
        self._api_cache_repo.save_cached_game(info)

    def save_cached_games_bulk(self, games: list[Any]) -> None:
        """Saves multiple GameInfo objects inside a single database transaction."""
        self._api_cache_repo.save_cached_games_bulk(games)

    def get_cached_game(self, game_id: str, source: str | None = None) -> Any | None:
        """Retrieves a single GameInfo object from cache by its ID and source."""
        return self._api_cache_repo.get_cached_game(game_id, source)

    def get_cached_games_for_date(self, source: str, date: str, username: str) -> list[Any]:
        """Retrieves cached games matching source, date, and containing username."""
        return self._api_cache_repo.get_cached_games_for_date(source, date, username)

    def clear_api_cache(self) -> None:
        """Clears all games from the API cache and reclaims disk space via VACUUM."""
        self._api_cache_repo.clear_api_cache()

    # --- Explorer Cache Methods ---

    def save_explorer_cache(self, fen: str, response_json: str) -> None:
        """Saves a Lichess explorer response json for a given FEN."""
        self._explorer_cache_repo.save_explorer_cache(fen, response_json)

    def prune_explorer_cache(self, cursor: sqlite3.Cursor | None = None) -> int:
        """Prunes cached opening explorer responses older than EXPLORER_CACHE_TTL_SECONDS."""
        return self._explorer_cache_repo.prune_explorer_cache(cursor=cursor)

    def get_explorer_cache(self, fen: str) -> str | None:
        """Retrieves a cached explorer response json by FEN, deleting expired entries."""
        return self._explorer_cache_repo.get_explorer_cache(fen)

    def clear_explorer_cache(self) -> int:
        """Deletes every cached explorer response; returns the removed row count."""
        return self._explorer_cache_repo.clear_explorer_cache()

    # --- Profile Cache Methods ---

    def get_cached_profile(self, platform: str, username: str) -> CachedProfile | None:
        """Retrieves a cached public profile (possibly stale) for offline display."""
        return self._profile_cache_repo.get_profile(platform, username)

    def save_cached_profile(
        self,
        platform: str,
        username: str,
        profile: dict[str, Any],
        avatar_bytes: bytes | None = None,
        avatar_mime: str | None = None,
        avatar_url: str | None = None,
    ) -> None:
        """Stores a fetched profile and avatar for the settings preview."""
        self._profile_cache_repo.save_profile(
            platform,
            username,
            profile,
            avatar_bytes=avatar_bytes,
            avatar_mime=avatar_mime,
            avatar_url=avatar_url,
        )

    def prune_profile_cache(self, max_age_days: int | None = None) -> int:
        """Removes profiles older than the offline grace period."""
        return self._profile_cache_repo.prune_profile_cache(max_age_days=max_age_days)

    def clear_profile_cache(self) -> int:
        """Deletes every cached profile; returns the removed row count."""
        return self._profile_cache_repo.clear_profile_cache()

    # --- Whole-store operations ---

    def clear_all_data(self) -> None:
        """Delete games and every cache table, then reclaim disk space.

        Used by the reset action. Raises on failure so the caller can report it
        instead of showing a false success message.
        """
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                for table in DATA_TABLES:
                    cursor.execute(f"DELETE FROM {table}")
                conn.commit()
                cursor.execute("VACUUM")
            logger.info("All local game and cache data cleared.")
        except Exception as e:
            logger.error("Failed to clear all data: %s", e)
            raise


