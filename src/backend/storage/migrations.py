"""
Database initialization, schema migrations, and indexing.
"""

import hashlib
import io
import json
import os
import sqlite3
from collections import Counter

import chess.pgn

from src.backend.analysis.tactics.constants import TACTICS_VERSION
from src.backend.analysis.tactics.enrichment import enrich_summary_with_tactics
from src.backend.domain.termination import detect_termination
from src.backend.storage.db_connection import get_db_connection
from src.backend.storage.game_identity import (
    game_content_identity,
    game_date_value,
    game_end_time,
    same_game_content,
)
from src.backend.storage.models import MoveAnalysis
from src.backend.storage.pgn_parser import normalize_lichess_site_for_id
from src.backend.storage.schema_constants import CURRENT_SCHEMA_VERSION
from src.backend.storage.tags_repo import MAX_TAGS_PER_GAME
from src.utils.logger import logger


def _create_pre_migration_backup(conn: sqlite3.Connection, db_path: str) -> None:
    if db_path != ":memory:" and os.path.exists(db_path) and os.path.getsize(db_path) > 0:
        backup_path = f"{db_path}.bak"
        try:
            with sqlite3.connect(backup_path) as bck:
                conn.backup(bck)
            logger.info("Created pre-migration database snapshot at %s", backup_path)
        except Exception as backup_err:
            logger.warning("Could not create pre-migration backup: %s", backup_err)


def _ensure_tables_and_columns(cursor: sqlite3.Cursor) -> None:
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS games (
            id TEXT PRIMARY KEY,
            white TEXT,
            black TEXT,
            result TEXT,
            date TEXT,
            event TEXT,
            pgn TEXT,
            summary_json TEXT,
            timestamp REAL
        )
    """)

    new_columns = [
        ("white_elo", "TEXT"),
        ("black_elo", "TEXT"),
        ("time_control", "TEXT"),
        ("eco", "TEXT"),
        ("termination", "TEXT"),
        ("opening", "TEXT"),
        ("starting_fen", "TEXT"),
        ("source", "TEXT"),
        ("chess960", "INTEGER"),
        ("moves_json", "TEXT"),
        ("speed_category", "TEXT"),
        ("book_exit_ply", "INTEGER"),
        ("white_opening_acc", "REAL"),
        ("black_opening_acc", "REAL"),
        ("white_middlegame_acc", "REAL"),
        ("black_middlegame_acc", "REAL"),
        ("white_endgame_acc", "REAL"),
        ("black_endgame_acc", "REAL"),
        ("white_pieces_hung", "INTEGER DEFAULT 0"),
        ("black_pieces_hung", "INTEGER DEFAULT 0"),
        ("white_brilliant_count", "INTEGER DEFAULT 0"),
        ("black_brilliant_count", "INTEGER DEFAULT 0"),
        ("white_great_count", "INTEGER DEFAULT 0"),
        ("black_great_count", "INTEGER DEFAULT 0"),
        ("termination_mode", "TEXT"),
        ("ai_summary", "TEXT"),
        ("move_count", "INTEGER NOT NULL DEFAULT 0"),
        ("last_fen", "TEXT"),
        ("analysis_status", "TEXT"),
        ("is_favorite", "INTEGER NOT NULL DEFAULT 0"),
    ]

    cursor.execute("PRAGMA table_info(games)")
    existing_cols = {row[1] for row in cursor.fetchall()}

    for col_name, col_type in new_columns:
        if col_name not in existing_cols:
            try:
                logger.info("Migrating DB: Adding column %s", col_name)
                cursor.execute(f"ALTER TABLE games ADD COLUMN {col_name} {col_type}")
            except Exception as e:
                logger.error("Failed to add column %s: %s", col_name, e)


def _backfill_list_metadata(cursor: sqlite3.Cursor) -> None:
    """Populate ``move_count``/``last_fen`` for rows saved before they existed.

    List rows are rendered from light columns only, so any value that would
    otherwise require parsing ``moves_json`` must be materialised once here.
    """
    cursor.execute(
        "SELECT id, moves_json, summary_json FROM games "
        "WHERE move_count IS NULL OR last_fen IS NULL"
    )
    rows = cursor.fetchall()
    if not rows:
        return

    import json

    updates: list[tuple[int | None, str | None, str]] = []
    for game_id, moves_json, summary_json in rows:
        move_count: int | None = None
        last_fen: str | None = None

        moves_data: list = []
        if moves_json:
            try:
                parsed = json.loads(moves_json)
                if isinstance(parsed, list):
                    moves_data = parsed
            except (json.JSONDecodeError, TypeError, ValueError):
                moves_data = []

        if moves_data:
            move_count = (len(moves_data) + 1) // 2
        elif summary_json:
            try:
                total_plies = int(json.loads(summary_json).get("total_moves") or 0)
            except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
                total_plies = 0
            if total_plies > 0:
                move_count = (total_plies + 1) // 2

        if moves_data:
            last_fen = _fen_after_last_move(moves_data[-1])

        if move_count is not None or last_fen is not None:
            updates.append((move_count, last_fen, game_id))

    if updates:
        cursor.executemany(
            "UPDATE games SET move_count = COALESCE(?, move_count), "
            "last_fen = COALESCE(?, last_fen) WHERE id = ?",
            updates,
        )
        logger.info("Migrating DB: backfilled list metadata for %d games", len(updates))
    cursor.execute("UPDATE games SET move_count = 0 WHERE move_count IS NULL")


def _fen_after_last_move(move: dict) -> str | None:
    """Return the FEN after ``move`` using its pre-move FEN and UCI move."""
    import chess

    fen_before = move.get("fen_before")
    uci = move.get("uci")
    if not fen_before or not uci:
        return None
    try:
        board = chess.Board(fen_before)
        board.push(chess.Move.from_uci(uci))
        return board.fen()
    except (ValueError, AssertionError):
        return None


def _backfill_termination_mode(cursor: sqlite3.Cursor) -> None:
    """Recompute termination and opening metadata from the PGN.

    Older databases could keep a stale fallback description ("won by
    resignation") even after the PGN's final move proved checkmate. They could
    also keep an API/local-book opening that disagreed with the PGN headers.
    The PGN is the shared source used by the analysis panel and History.

    Only rows that are missing normalized metadata are visited, the mainline is
    replayed once on a single board, and all updates are written in one batch.
    """
    cursor.execute(
        "SELECT id, result, termination, pgn, starting_fen, chess960, "
        "opening, eco FROM games "
        "WHERE termination_mode IS NULL OR termination_mode = '' "
        "   OR termination IS NULL OR termination = '' "
        "   OR opening IS NULL OR eco IS NULL"
    )
    rows_to_migrate = cursor.fetchall()
    if not rows_to_migrate:
        return

    updates: list[tuple[str, str, str | None, str | None, str]] = []
    for gid, res, term, pgn_str, s_fen, is_960, stored_opening, stored_eco in rows_to_migrate:
        try:
            headers: dict[str, str] = {
                "Result": res or "*",
                "Termination": term or "",
            }
            moves: list[MoveAnalysis] = []
            final_board = None
            header_term = (term or "").strip().lower()
            pgn_opening = stored_opening
            pgn_eco = stored_eco

            if pgn_str:
                try:
                    parsed_headers = chess.pgn.read_headers(io.StringIO(pgn_str))
                except (ValueError, KeyError):
                    parsed_headers = None
                if parsed_headers:
                    headers = dict(parsed_headers)
                    header_term = str(headers.get("Termination", "")).strip().lower()
                    pgn_opening = headers.get("Opening") or stored_opening
                    pgn_eco = headers.get("ECO") or stored_eco

                    # Keep a specific stored reason when the PGN uses the
                    # generic "Normal" marker; the board still wins first.
                    stored_term = (term or "").strip()
                    if (
                        header_term in ("", "normal", "unknown", "?")
                        and stored_term.lower()
                        not in ("", "normal", "unknown", "?")
                    ):
                        headers["Termination"] = stored_term

                    # Generic headers carry no reason: replay the game once so
                    # the board state can identify mate, stalemate, repetition,
                    # etc. SAN is not needed for termination detection.
                    if header_term in ("", "normal", "unknown", "?"):
                        game = chess.pgn.read_game(io.StringIO(pgn_str))
                        if game:
                            headers = dict(game.headers)
                            if headers.get("Termination", "").strip().lower() in (
                                "",
                                "normal",
                                "unknown",
                                "?",
                            ):
                                headers["Termination"] = stored_term
                            board = game.board()
                            for node in game.mainline():
                                move = node.move
                                moves.append(
                                    MoveAnalysis(
                                        move_number=board.fullmove_number,
                                        ply=board.ply(),
                                        san="",
                                        uci=move.uci(),
                                        fen_before="",
                                    )
                                )
                                board.push(move)
                            final_board = board

            headers.setdefault("Result", res or "*")
            headers.setdefault("Termination", term or "")
            mode, desc = detect_termination(
                headers=headers,
                moves=moves,
                starting_fen=s_fen,
                chess960=bool(is_960),
                board=final_board,
            )
            stored_term = (term or "").strip()
            clean_term = desc
            if (
                mode
                not in (
                    "checkmate",
                    "stalemate",
                    "insufficient_material",
                    "threefold_repetition",
                    "fifty_moves",
                )
                and stored_term.lower() not in ("", "normal", "unknown", "?")
            ):
                clean_term = stored_term
            updates.append((mode, clean_term, pgn_opening, pgn_eco, gid))
        except Exception as e:
            logger.error("Failed to backfill termination for game %s: %s", gid, e)

    if updates:
        cursor.executemany(
            "UPDATE games SET termination_mode = ?, termination = ?, "
            "opening = ?, eco = ? WHERE id = ?",
            updates,
        )
        logger.info(
            "Migrating DB: normalized termination and opening for %d games",
            len(updates),
        )


def _game_richness(
    summary_json: str | None,
    ai_summary: str | None,
    timestamp: float | None,
) -> tuple[int, int, int, float]:
    """Rank duplicate rows so the analysed copy always survives a merge."""
    try:
        summary = json.loads(summary_json or "{}")
    except (TypeError, ValueError):
        summary = {}

    status = str(summary.get("analysis_status") or "")
    status_rank = {
        "completed": 4,
        "paused": 3,
        "in_progress": 2,
        "not_started": 1,
    }.get(status, 0)
    try:
        analyzed_moves = int(summary.get("analyzed_moves") or 0)
    except (TypeError, ValueError):
        analyzed_moves = 0
    try:
        saved_at = float(timestamp or 0.0)
    except (TypeError, ValueError):
        saved_at = 0.0

    return status_rank, analyzed_moves, int(bool(ai_summary)), saved_at


def _deduplicate_lichess_games(cursor: sqlite3.Cursor) -> None:
    """
    Merge history rows that differ only in the Lichess Site URL spelling.

    Older rows were hashed with ``lichess.org/game/<id>`` while a later Load
    Game change produced ``lichess.org/<id>``, creating a second primary key
    for the same game. Re-keying to the normalized hash is idempotent.
    """
    try:
        cursor.execute(
            "SELECT id, pgn, summary_json, ai_summary, timestamp "
            "FROM games WHERE pgn LIKE '%lichess.org/%'"
        )
        rows = cursor.fetchall()
    except Exception as e:
        logger.warning("Could not scan Lichess games for duplicate cleanup: %s", e)
        return

    groups: dict[str, list[tuple]] = {}
    for row in rows:
        gid, pgn = row[0], row[1] or ""
        raw_id = hashlib.md5(pgn.encode("utf-8"), usedforsecurity=False).hexdigest()
        canonical_id = hashlib.md5(
            normalize_lichess_site_for_id(pgn).encode("utf-8"),
            usedforsecurity=False,
        ).hexdigest()

        # Leave imported games with a user-supplied/custom ID untouched.
        if gid not in (raw_id, canonical_id):
            continue
        groups.setdefault(canonical_id, []).append(row)

    merged = 0
    for canonical_id, group in groups.items():
        if len(group) == 1 and group[0][0] == canonical_id:
            continue

        keeper = max(group, key=lambda r: _game_richness(r[2], r[3], r[4]))
        keeper_id = keeper[0]

        if not keeper[3]:
            inherited_summary = next((r[3] for r in group if r[3]), None)
            if inherited_summary:
                cursor.execute(
                    "UPDATE games SET ai_summary = ? WHERE id = ?",
                    (inherited_summary, keeper_id),
                )

        for row in group:
            if row[0] != keeper_id:
                cursor.execute("DELETE FROM games WHERE id = ?", (row[0],))

        if keeper_id != canonical_id:
            cursor.execute(
                "UPDATE games SET id = ? WHERE id = ?",
                (canonical_id, keeper_id),
            )

        if len(group) > 1:
            merged += len(group) - 1
            logger.info(
                "DB Migration: merged %d duplicate row(s) for Lichess game %s",
                len(group) - 1,
                canonical_id,
            )
        else:
            logger.debug("DB Migration: re-keyed Lichess game %s", canonical_id)

    if merged:
        logger.info("DB Migration: removed %d duplicate Lichess game row(s).", merged)


def _create_performance_indexes(cursor: sqlite3.Cursor) -> None:
    indexes = [
        (
            "idx_games_white_lower",
            "CREATE INDEX IF NOT EXISTS idx_games_white_lower ON games(LOWER(white))",
        ),
        (
            "idx_games_black_lower",
            "CREATE INDEX IF NOT EXISTS idx_games_black_lower ON games(LOWER(black))",
        ),
        (
            "idx_games_timestamp",
            "CREATE INDEX IF NOT EXISTS idx_games_timestamp ON games(timestamp DESC)",
        ),
        (
            "idx_games_speed",
            "CREATE INDEX IF NOT EXISTS idx_games_speed ON games(speed_category)",
        ),
        (
            "idx_games_date",
            "CREATE INDEX IF NOT EXISTS idx_games_date ON games(date)",
        ),
        (
            "idx_games_opening",
            "CREATE INDEX IF NOT EXISTS idx_games_opening ON games(opening)",
        ),
        (
            "idx_games_source",
            "CREATE INDEX IF NOT EXISTS idx_games_source ON games(source)",
        ),
        (
            "idx_games_move_count",
            "CREATE INDEX IF NOT EXISTS idx_games_move_count ON games(move_count)",
        ),
        (
            "idx_games_move_count_order",
            "CREATE INDEX IF NOT EXISTS idx_games_move_count_order "
            "ON games(move_count DESC, timestamp DESC, id DESC)",
        ),
        (
            "idx_games_move_count_asc",
            "CREATE INDEX IF NOT EXISTS idx_games_move_count_asc "
            "ON games(move_count ASC, timestamp DESC, id DESC)",
        ),
        (
            "idx_games_status_move_count",
            "CREATE INDEX IF NOT EXISTS idx_games_status_move_count "
            "ON games(analysis_status, move_count DESC, timestamp DESC, id DESC)",
        ),
        (
            "idx_games_analysis_status",
            "CREATE INDEX IF NOT EXISTS idx_games_analysis_status "
            "ON games(analysis_status)",
        ),
        (
            "idx_games_favorite_timestamp",
            "CREATE INDEX IF NOT EXISTS idx_games_favorite_timestamp "
            "ON games(is_favorite, timestamp DESC, id DESC)",
        ),
    ]
    for idx_name, idx_sql in indexes:
        try:
            cursor.execute(idx_sql)
        except Exception as e:
            logger.warning("Could not create index %s: %s", idx_name, e)


def _backfill_analysis_status(cursor: sqlite3.Cursor) -> None:
    """Persist analysis status into ``summary_json`` and its filter column.

    List rows no longer load ``moves_json``, so status must come from the stored
    summary. Runs on every startup until no row is missing it, which also heals
    databases that were already migrated past an earlier schema version.
    """
    cursor.execute(
        "SELECT id, moves_json, summary_json, analysis_status FROM games "
        "WHERE summary_json IS NULL "
        "OR summary_json NOT LIKE '%analysis_status%' "
        "OR analysis_status IS NULL"
    )
    rows = cursor.fetchall()
    if not rows:
        return

    import json

    updates: list[tuple[str, str, str]] = []
    for game_id, moves_json, summary_json, stored_status in rows:
        try:
            summary = json.loads(summary_json) if summary_json else {}
        except (json.JSONDecodeError, TypeError, ValueError):
            summary = {}
        if not isinstance(summary, dict):
            summary = {}

        existing_status = str(
            summary.get("analysis_status") or ""
        ).strip().lower()
        status = existing_status
        if status not in ("not_started", "unanalyzed", "paused", "completed"):
            moves_data: list = []
            if moves_json:
                try:
                    parsed = json.loads(moves_json)
                    if isinstance(parsed, list):
                        moves_data = parsed
                except (json.JSONDecodeError, TypeError, ValueError):
                    moves_data = []

            total = len(moves_data)
            analyzed = sum(1 for move in moves_data if move.get("classification"))

            if total == 0 or analyzed == 0:
                status = "not_started"
            elif analyzed < total:
                status = "paused"
            else:
                # Mirrors GameAnalysis.status: a fully analysed game is complete
                # even when the stored summary predates accuracy tracking.
                status = "completed"

            summary["analysis_status"] = status
            summary["analyzed_moves"] = analyzed
            summary.setdefault("total_moves", total)
            summary_json = json.dumps(summary)

        if status == stored_status and existing_status == status:
            continue
        updates.append((summary_json, status, game_id))

    if updates:
        cursor.executemany(
            "UPDATE games SET summary_json = ?, analysis_status = ? WHERE id = ?",
            updates,
        )
        logger.info("Migrating DB: backfilled analysis status for %d games", len(updates))


_UPDATE_BATCH_SIZE = 200
_TACTICS_UPDATE_SQL = """
UPDATE games SET
    summary_json = ?,
    speed_category = COALESCE(speed_category, ?),
    book_exit_ply = ?,
    white_opening_acc = ?,
    black_opening_acc = ?,
    white_middlegame_acc = ?,
    black_middlegame_acc = ?,
    white_endgame_acc = ?,
    black_endgame_acc = ?,
    white_pieces_hung = ?,
    black_pieces_hung = ?,
    white_brilliant_count = ?,
    black_brilliant_count = ?,
    white_great_count = ?,
    black_great_count = ?
WHERE id = ?
"""


def _backfill_legacy_tactics(cursor: sqlite3.Cursor) -> None:
    try:
        cursor.execute(
            "SELECT id, moves_json, result, speed_category, summary_json "
            "FROM games "
            "WHERE moves_json IS NOT NULL AND moves_json != '' "
            "  AND ("
            "    summary_json IS NULL OR summary_json = '' "
            "    OR summary_json NOT LIKE '%hung_pieces_details%' "
            f"    OR summary_json NOT LIKE '%\"tactics_version\": {TACTICS_VERSION}%'"
            "  )"
        )
        rows = cursor.fetchall()
        if not rows:
            return

        logger.info("Migrating DB: Backfilling legacy tactics for %d games...", len(rows))

        updates: list[tuple] = []
        for gid, m_json, res, speed, s_json in rows:
            try:
                moves_data = json.loads(m_json)
                s_cat = speed or "Blitz"
                raw_summary = json.loads(s_json) if s_json else {}
                s_dict, tactics_w, tactics_b = enrich_summary_with_tactics(
                    raw_summary, moves_data, res, speed_category=s_cat
                )

                w_hanging = tactics_w.get("hanging_metrics", {})
                b_hanging = tactics_b.get("hanging_metrics", {})
                w_phase = tactics_w.get("phase_accuracies", {})
                b_phase = tactics_b.get("phase_accuracies", {})
                w_counts = Counter(
                    b.get("classification") for b in tactics_w.get("brilliancies", [])
                )
                b_counts = Counter(
                    b.get("classification") for b in tactics_b.get("brilliancies", [])
                )
                b_exit = tactics_w.get("book_exit_ply")

                updates.append(
                    (
                        json.dumps(s_dict),
                        s_cat,
                        b_exit,
                        w_phase.get("opening"),
                        b_phase.get("opening"),
                        w_phase.get("middlegame"),
                        b_phase.get("middlegame"),
                        w_phase.get("endgame"),
                        b_phase.get("endgame"),
                        w_hanging.get("total_hung", 0),
                        b_hanging.get("total_hung", 0),
                        w_counts.get("Brilliant", 0),
                        b_counts.get("Brilliant", 0),
                        w_counts.get("Great", 0),
                        b_counts.get("Great", 0),
                        gid,
                    )
                )
                # Bound migration memory: summaries can be large on big
                # libraries, so flush instead of holding every row.
                if len(updates) >= _UPDATE_BATCH_SIZE:
                    cursor.executemany(_TACTICS_UPDATE_SQL, updates)
                    updates.clear()
            except Exception as exc:
                logger.warning("Failed backfilling tactics for game %s: %s", gid, exc)

        if updates:
            cursor.executemany(_TACTICS_UPDATE_SQL, updates)

        logger.info("DB Migration: Successfully backfilled tactics for %d legacy games.", len(rows))
    except Exception as e:
        logger.warning("Could not execute legacy tactics backfill: %s", e)


def _init_cache_tables(cursor: sqlite3.Cursor) -> None:
    try:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS api_game_cache (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                white TEXT NOT NULL,
                black TEXT NOT NULL,
                result TEXT NOT NULL,
                date TEXT NOT NULL,
                pgn TEXT NOT NULL,
                white_elo TEXT,
                black_elo TEXT,
                time_class TEXT,
                move_count INTEGER,
                opening TEXT,
                cached_at TEXT NOT NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS explorer_cache (
                fen TEXT PRIMARY KEY,
                response_json TEXT NOT NULL,
                cached_at REAL NOT NULL
            )
        """)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS api_profile_cache (
                platform TEXT NOT NULL,
                username_key TEXT NOT NULL,
                username TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                avatar_url TEXT,
                avatar_blob BLOB,
                avatar_mime TEXT,
                fetched_at REAL NOT NULL,
                PRIMARY KEY (platform, username_key)
            )
        """)
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_api_cache_date ON api_game_cache(source, date)"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_api_cache_white ON api_game_cache(LOWER(white))"
        )
        cursor.execute(
            "CREATE INDEX IF NOT EXISTS idx_api_cache_black ON api_game_cache(LOWER(black))"
        )
    except Exception as e:
        logger.error("Failed to initialize API/Explorer cache tables: %s", e)


def _init_batch_tables(cursor: sqlite3.Cursor) -> None:
    """Create the single-queue batch-analysis tables.

    There is deliberately one queue row. A completed/cancelled summary stays
    until dismissed, and a paused queue survives restart; starting another
    batch replaces the row after the UI resolves the conflict.
    """
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS analysis_batches (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            state TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            elapsed_seconds REAL NOT NULL DEFAULT 0
        )
    """)
    cursor.execute("PRAGMA table_info(analysis_batches)")
    if "elapsed_seconds" not in {row[1] for row in cursor.fetchall()}:
        cursor.execute(
            "ALTER TABLE analysis_batches "
            "ADD COLUMN elapsed_seconds REAL NOT NULL DEFAULT 0"
        )
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS analysis_batch_items (
            batch_id INTEGER NOT NULL,
            position INTEGER NOT NULL,
            game_id TEXT NOT NULL,
            intent TEXT NOT NULL,
            outcome TEXT NOT NULL,
            error TEXT,
            PRIMARY KEY (batch_id, game_id)
        )
    """)
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_batch_items_game "
        "ON analysis_batch_items(game_id)"
    )


def _needs_analysis_status_backfill(cursor: sqlite3.Cursor) -> bool:
    """Cheap indexed check used to heal rows without a stored status."""
    cursor.execute("SELECT 1 FROM games WHERE analysis_status IS NULL LIMIT 1")
    return cursor.fetchone() is not None


def _init_tag_tables(cursor: sqlite3.Cursor) -> None:
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS tags (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL COLLATE NOCASE UNIQUE,
            created_at REAL NOT NULL DEFAULT 0
        )
        """
    )
    cursor.execute(
        """
        CREATE TABLE IF NOT EXISTS game_tags (
            game_id TEXT NOT NULL,
            tag_id INTEGER NOT NULL,
            PRIMARY KEY (game_id, tag_id)
        )
        """
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_game_tags_tag_game "
        "ON game_tags(tag_id, game_id)"
    )
    cursor.execute(
        "CREATE INDEX IF NOT EXISTS idx_game_tags_game_tag "
        "ON game_tags(game_id, tag_id)"
    )


def _deduplicate_game_content(cursor: sqlite3.Cursor) -> None:
    """Merge rows that are the same game saved with different PGN headers."""
    try:
        groups = cursor.execute(
            "SELECT LOWER(TRIM(white)), LOWER(TRIM(black)), TRIM(result), COUNT(*) "
            "FROM games GROUP BY 1, 2, 3 HAVING COUNT(*) > 1"
        ).fetchall()
    except Exception as exc:
        logger.debug("Could not scan duplicate game content: %s", exc)
        return
    if not groups:
        return

    columns = (
        "id",
        "white",
        "black",
        "result",
        "date",
        "pgn",
        "summary_json",
        "ai_summary",
        "timestamp",
        "is_favorite",
    )
    merged = 0
    cursor.execute("SAVEPOINT dedup_game_content")
    try:
        for group_white, group_black, group_result, _count in groups:
            raw_rows = cursor.execute(
                "SELECT id, white, black, result, date, pgn, summary_json, "
                "ai_summary, timestamp, is_favorite FROM games "
                "WHERE LOWER(TRIM(white)) = ? AND LOWER(TRIM(black)) = ? "
                "AND TRIM(result) = ?",
                (group_white, group_black, group_result),
            ).fetchall()
            records = [
                dict(zip(columns, raw, strict=True)) for raw in raw_rows
            ]
            for record in records:
                pgn = str(record.get("pgn") or "")
                record["content"] = game_content_identity(
                    record.get("white"),
                    record.get("black"),
                    record.get("result"),
                    pgn,
                )
                record["end_time"] = game_end_time(pgn)
                record["game_date"] = game_date_value(
                    pgn, str(record.get("date") or "")
                )

            clusters: list[list[dict]] = []
            for record in records:
                if not str(record.get("pgn") or "").strip():
                    clusters.append([record])
                    continue
                for cluster in clusters:
                    if any(
                        same_game_content(
                            record["content"],
                            record["end_time"],
                            record["game_date"],
                            other["content"],
                            other["end_time"],
                            other["game_date"],
                        )
                        for other in cluster
                    ):
                        cluster.append(record)
                        break
                else:
                    clusters.append([record])

            for cluster in clusters:
                if len(cluster) <= 1:
                    continue
                keeper = max(
                    cluster,
                    key=lambda row: _game_richness(
                        row.get("summary_json"),
                        row.get("ai_summary"),
                        row.get("timestamp"),
                    ),
                )
                keeper_id = str(keeper["id"])
                favorite = 1 if any(row.get("is_favorite") for row in cluster) else 0
                ai_summary = keeper.get("ai_summary") or next(
                    (row.get("ai_summary") for row in cluster if row.get("ai_summary")),
                    None,
                )
                cursor.execute(
                    "UPDATE games SET is_favorite = ?, ai_summary = ? WHERE id = ?",
                    (favorite, ai_summary, keeper_id),
                )

                tag_ids: list[int] = []
                ordered = [keeper] + [
                    row for row in cluster if str(row["id"]) != keeper_id
                ]
                for row in ordered:
                    for (tag_id,) in cursor.execute(
                        "SELECT tag_id FROM game_tags WHERE game_id = ? "
                        "ORDER BY tag_id",
                        (str(row["id"]),),
                    ).fetchall():
                        if int(tag_id) not in tag_ids:
                            tag_ids.append(int(tag_id))
                tag_ids = tag_ids[:MAX_TAGS_PER_GAME]

                for row in cluster:
                    row_id = str(row["id"])
                    cursor.execute(
                        "DELETE FROM game_tags WHERE game_id = ?", (row_id,)
                    )
                    if row_id == keeper_id:
                        continue
                    cursor.execute(
                        "UPDATE OR IGNORE analysis_batch_items "
                        "SET game_id = ? WHERE game_id = ?",
                        (keeper_id, row_id),
                    )
                    cursor.execute(
                        "DELETE FROM analysis_batch_items WHERE game_id = ?",
                        (row_id,),
                    )
                    cursor.execute("DELETE FROM games WHERE id = ?", (row_id,))
                    merged += 1

                for tag_id in tag_ids:
                    cursor.execute(
                        "INSERT OR IGNORE INTO game_tags(game_id, tag_id) "
                        "VALUES (?, ?)",
                        (keeper_id, tag_id),
                    )
    except Exception as exc:
        cursor.execute("ROLLBACK TO dedup_game_content")
        cursor.execute("RELEASE dedup_game_content")
        logger.warning("Could not merge duplicate history games: %s", exc)
        return
    cursor.execute("RELEASE dedup_game_content")
    if merged:
        logger.info(
            "DB cleanup: merged %d duplicate history game row(s).", merged
        )


def _quick_check(cursor: sqlite3.Cursor) -> None:
    """Run an integrity check after a schema change, not on every open."""
    try:
        cursor.execute("PRAGMA quick_check(1)")
        check_res = cursor.fetchone()
        if check_res and check_res[0] != "ok":
            logger.warning("Database quick_check warning: %s", check_res[0])
    except Exception as e:
        logger.debug("Could not execute PRAGMA quick_check: %s", e)


def init_db(db_path: str) -> None:
    """
    Initializes database tables and applies schema migrations once.

    Opening an up-to-date database must stay flat: the expensive backfills and
    integrity check are migration steps, not startup steps.
    """
    try:
        with get_db_connection(db_path) as conn:
            cursor = conn.cursor()

            # Ensure basic table exists
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS games (
                    id TEXT PRIMARY KEY,
                    white TEXT,
                    black TEXT,
                    result TEXT,
                    date TEXT,
                    event TEXT,
                    pgn TEXT,
                    summary_json TEXT,
                    timestamp REAL
                )
            """)

            # Check schema version
            cursor.execute("PRAGMA user_version")
            user_ver_row = cursor.fetchone()
            current_version = user_ver_row[0] if user_ver_row else 0

            if current_version < CURRENT_SCHEMA_VERSION:
                _create_pre_migration_backup(conn, db_path)
                # Version 10 owns the legacy schema normalization; version 11
                # adds the persisted favorite column/index without re-running
                # the expensive legacy data backfills on a v10 database.
                if current_version < 11:
                    _ensure_tables_and_columns(cursor)
                    if current_version < 10:
                        _backfill_termination_mode(cursor)
                        _backfill_list_metadata(cursor)
                        _deduplicate_lichess_games(cursor)
                    _create_performance_indexes(cursor)
                _backfill_legacy_tactics(cursor)
                _backfill_analysis_status(cursor)
            elif _needs_analysis_status_backfill(cursor):
                _backfill_analysis_status(cursor)

            _init_cache_tables(cursor)
            _init_batch_tables(cursor)
            _init_tag_tables(cursor)

            if current_version < CURRENT_SCHEMA_VERSION:
                _deduplicate_game_content(cursor)
                _quick_check(cursor)
                cursor.execute(f"PRAGMA user_version = {CURRENT_SCHEMA_VERSION}")
            conn.commit()
    except Exception as e:
        logger.error("Failed to initialize game history DB: %s", e)
