"""
Repository for chess game analysis persistence, querying, and hydration.
"""

import hashlib
import json
import sqlite3
import time
import uuid
from collections import Counter
from collections.abc import Iterator
from typing import Any

from src.backend.analysis.tactics.enrichment import (
    enrich_summary_with_tactics,
    has_current_tactics,
)
from src.backend.storage.db_connection import get_db_connection
from src.backend.storage.game_identity import (
    game_content_identity,
    game_date_value,
    game_end_time,
    game_identity_key,
    same_game_content,
)
from src.backend.storage.game_query import (
    _BATCHABLE_STATUS_SQL,
    GameCursor,
    GamePage,
    GameQuery,
    _page_comparison_sql,
    build_filters,
    build_order_by,
    sort_fields,
    sort_key_from_row,
)
from src.backend.storage.models import GameAnalysis
from src.backend.storage.pgn_parser import (
    move_count_from_pgn,
    normalize_lichess_site_for_id,
)
from src.backend.storage.schema_constants import (
    _LIGHT_GAME_COLS_SQL,
    INSERT_GAME_IGNORE_SQL,
    INSERT_GAME_SQL,
    LIGHT_GAME_COLUMNS,
)
from src.backend.storage.tags_repo import attach_tags
from src.utils.logger import logger

_STATS_BASE_COLS_SQL: str = ", ".join(
    col for col in LIGHT_GAME_COLUMNS if col != "summary_json"
)

_GENERIC_TERMINATIONS = {"", "normal", "unknown", "?"}
_BOARD_TERMINAL_MODES = {
    "checkmate",
    "stalemate",
    "insufficient_material",
    "threefold_repetition",
    "fifty_moves",
}


def _canonical_termination(mode: str, description: str, stored: str | None) -> str:
    """Keep source-specific wording unless the board proves a terminal result."""
    text = (stored or "").strip()
    if mode not in _BOARD_TERMINAL_MODES and text.lower() not in _GENERIC_TERMINATIONS:
        return text
    return description


def _to_float(val: Any) -> float | None:
    try:
        return float(val) if val is not None and str(val).strip() != "" else None
    except (ValueError, TypeError):
        return None


def _to_int(val: Any) -> int:
    try:
        return int(val) if val is not None and str(val).strip() != "" else 0
    except (ValueError, TypeError):
        return 0


def _to_int_or_none(val: Any) -> int | None:
    try:
        return int(val) if val is not None and str(val).strip() != "" else None
    except (ValueError, TypeError):
        return None


def _make_game_id(pgn: str | None) -> str:
    if pgn and pgn.strip():
        normalized = normalize_lichess_site_for_id(pgn)
        return hashlib.md5(normalized.encode("utf-8"), usedforsecurity=False).hexdigest()
    return str(uuid.uuid4())


def _fen_after_move(fen_before: str | None, uci: str | None, chess960: bool = False) -> str | None:
    """Return the FEN after ``uci`` played from ``fen_before``.

    Stored at ingestion so list rows can render a board thumbnail without
    loading the full move list.
    """
    if not fen_before or not uci:
        return None
    import chess

    try:
        board = chess.Board(fen_before, chess960=chess960)
        board.push(chess.Move.from_uci(uci))
        return board.fen()
    except (ValueError, AssertionError):
        return None


def _normalize_analysis_status(
    summary: dict[str, Any], moves_data: list[Any] | None
) -> str | None:
    """Return the filterable status for externally supplied game rows.

    Missing status is left as ``None``: legacy rows without a summary are
    treated as analyzed, matching the metrics dashboard.
    """
    status = str(summary.get("analysis_status") or "").strip().lower()
    if status in ("not_started", "unanalyzed", "paused", "completed"):
        return status

    analyzed = _to_int_or_none(summary.get("analyzed_moves"))
    total = _to_int_or_none(summary.get("total_moves"))
    if analyzed is None and isinstance(moves_data, list) and moves_data:
        total = len(moves_data)
        analyzed = sum(
            1
            for move in moves_data
            if isinstance(move, dict) and move.get("classification")
        )

    if analyzed is None:
        return None
    if analyzed <= 0:
        return "not_started"
    if total and analyzed < total:
        return "paused"
    return "completed"


class GamesRepo:
    """Manages persistence, retrieval, and hydration of analyzed games."""

    def __init__(self, db_path: str):
        self.db_path = db_path

    def _get_connection(self):
        return get_db_connection(self.db_path)

    @staticmethod
    def _row_to_legacy_tuple(row: dict[str, Any]) -> tuple:
        """
        Backwards-compatible tuple conversion in exact original schema order.
        """
        return (
            row["id"],
            row["white"],
            row["black"],
            row["result"],
            row["date"],
            row["event"],
            row["pgn"],
            row["summary_json"],
            row["timestamp"],
            row["white_elo"],
            row["black_elo"],
            row["time_control"],
            row["eco"],
            row["termination"],
            row["termination_mode"],
            row["opening"],
            row["starting_fen"],
            row["source"],
            row["chess960"],
            row["moves_json"],
            row["speed_category"],
            row["book_exit_ply"],
            row["white_opening_acc"],
            row["black_opening_acc"],
            row["white_middlegame_acc"],
            row["black_middlegame_acc"],
            row["white_endgame_acc"],
            row["black_endgame_acc"],
            row["white_pieces_hung"],
            row["black_pieces_hung"],
            row["white_brilliant_count"],
            row["black_brilliant_count"],
            row["white_great_count"],
            row["black_great_count"],
            row.get("ai_summary"),
            row.get("move_count"),
            row.get("last_fen"),
        )

    def _prepare_game_analysis_row(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        timestamp: float | None = None,
    ) -> dict[str, Any]:
        game_id = game_analysis.game_id or _make_game_id(pgn_content)

        moves_data = [m.to_dict() for m in game_analysis.moves]
        moves_json = json.dumps(moves_data)
        move_count = (
            (len(game_analysis.moves) + 1) // 2
            if game_analysis.moves
            else (
                game_analysis.metadata.move_count
                or move_count_from_pgn(pgn_content)
            )
        ) or 0

        speed_category = game_analysis.metadata.speed_category or "Blitz"
        summary_dict = (
            dict(game_analysis.summary) if game_analysis.summary else {"white": {}, "black": {}}
        )
        summary_dict["analysis_status"] = game_analysis.status
        summary_dict["analyzed_moves"] = game_analysis.analyzed_moves_count
        summary_dict["total_moves"] = move_count or 0

        if has_current_tactics(summary_dict):
            tactics_white = summary_dict["white"]["tactics"]
            tactics_black = summary_dict["black"]["tactics"]
        else:
            summary_dict, tactics_white, tactics_black = enrich_summary_with_tactics(
                summary_dict,
                moves_data,
                game_analysis.metadata.result,
                speed_category=speed_category,
            )
        summary_json = json.dumps(summary_dict)

        white_hanging = tactics_white.get("hanging_metrics", {})
        black_hanging = tactics_black.get("hanging_metrics", {})
        white_phase = tactics_white.get("phase_accuracies", {})
        black_phase = tactics_black.get("phase_accuracies", {})

        w_counts = Counter(b.get("classification") for b in tactics_white.get("brilliancies", []))
        b_counts = Counter(b.get("classification") for b in tactics_black.get("brilliancies", []))

        from src.backend.domain.termination import detect_termination

        headers = dict(game_analysis.metadata.headers or {})
        generic_header = (headers.get("Termination") or "").strip().lower() in (
            "",
            "normal",
            "unknown",
            "?",
        )
        stored_term = (game_analysis.metadata.termination or "").strip()
        if generic_header and stored_term.lower() not in ("", "normal", "unknown", "?"):
            headers["Termination"] = stored_term
        headers.setdefault("Result", game_analysis.metadata.result)
        headers.setdefault("White", game_analysis.metadata.white)
        headers.setdefault("Black", game_analysis.metadata.black)

        term_mode, term_desc = detect_termination(
            headers=headers,
            moves=game_analysis.moves,
            starting_fen=game_analysis.metadata.starting_fen,
            chess960=game_analysis.metadata.chess960,
        )
        game_analysis.metadata.termination_mode = term_mode
        game_analysis.metadata.termination_description = term_desc
        game_analysis.metadata.termination = _canonical_termination(
            term_mode, term_desc, game_analysis.metadata.termination
        )

        save_ts = timestamp if timestamp is not None else time.time()

        return {
            "id": game_id,
            "white": game_analysis.metadata.white,
            "black": game_analysis.metadata.black,
            "result": game_analysis.metadata.result,
            "date": game_analysis.metadata.date,
            "event": game_analysis.metadata.event,
            "white_elo": game_analysis.metadata.white_elo,
            "black_elo": game_analysis.metadata.black_elo,
            "time_control": game_analysis.metadata.time_control,
            "speed_category": speed_category,
            "eco": game_analysis.metadata.eco,
            "opening": game_analysis.metadata.opening,
            "termination": game_analysis.metadata.termination,
            "termination_mode": game_analysis.metadata.termination_mode,
            "source": game_analysis.metadata.source,
            "starting_fen": game_analysis.metadata.starting_fen,
            "chess960": int(game_analysis.metadata.chess960),
            "book_exit_ply": tactics_white.get("book_exit_ply"),
            "white_opening_acc": white_phase.get("opening"),
            "black_opening_acc": black_phase.get("opening"),
            "white_middlegame_acc": white_phase.get("middlegame"),
            "black_middlegame_acc": black_phase.get("middlegame"),
            "white_endgame_acc": white_phase.get("endgame"),
            "black_endgame_acc": black_phase.get("endgame"),
            "white_pieces_hung": white_hanging.get("total_hung", 0),
            "black_pieces_hung": black_hanging.get("total_hung", 0),
            "white_brilliant_count": w_counts.get("Brilliant", 0),
            "black_brilliant_count": b_counts.get("Brilliant", 0),
            "white_great_count": w_counts.get("Great", 0),
            "black_great_count": b_counts.get("Great", 0),
            "move_count": move_count,
            "last_fen": (
                _fen_after_move(
                    game_analysis.moves[-1].fen_before,
                    game_analysis.moves[-1].uci,
                    chess960=bool(game_analysis.metadata.chess960),
                )
                if game_analysis.moves
                else game_analysis.metadata.last_fen
            ),
            "analysis_status": game_analysis.status,
            "is_favorite": int(bool(getattr(game_analysis, "is_favorite", False))),
            "pgn": pgn_content,
            "summary_json": summary_json,
            "moves_json": moves_json,
            "timestamp": save_ts,
            "ai_summary": game_analysis.ai_summary or None,
        }

    def _prepare_game_analysis_params(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        timestamp: float | None = None,
    ) -> tuple:
        row = self._prepare_game_analysis_row(game_analysis, pgn_content, timestamp=timestamp)
        return self._row_to_legacy_tuple(row)

    def _prepare_game_dict_row(self, d: dict[str, Any]) -> dict[str, Any]:
        pgn = str(d.get("pgn") or "")
        gid = str(d.get("id") or "") or _make_game_id(pgn)
        white = str(d.get("white") or "")
        black = str(d.get("black") or "")
        result = str(d.get("result") or "*")
        date_str = str(d.get("date") or "")
        event = str(d.get("event") or "")

        raw_ts = d.get("timestamp")
        try:
            timestamp = (
                float(raw_ts) if raw_ts is not None and str(raw_ts).strip() != "" else time.time()
            )
        except (ValueError, TypeError):
            timestamp = time.time()

        time_control = d.get("time_control") or None
        speed_category = d.get("speed_category") or None
        if not speed_category:
            from src.backend.storage.pgn_parser import PGNParser

            speed_category = PGNParser.detect_speed_category(time_control, event)

        moves_json = d.get("moves_json") or ""
        summary_json = d.get("summary_json") or ""
        summary_dict = {}
        if summary_json:
            try:
                summary_dict = json.loads(summary_json)
            except Exception:
                summary_dict = {}

        moves_data: list[Any] | None = None
        if moves_json:
            try:
                decoded_moves = json.loads(moves_json)
                if isinstance(decoded_moves, list):
                    moves_data = decoded_moves
            except (json.JSONDecodeError, TypeError, ValueError):
                moves_data = None

        if not has_current_tactics(summary_dict) and moves_data:
            try:
                summary_dict, _, _ = enrich_summary_with_tactics(
                    summary_dict, moves_data, result, speed_category=speed_category or "Blitz"
                )
                summary_json = json.dumps(summary_dict)
            except Exception as e:
                logger.debug("Failed computing tactics for dict row %s: %s", gid, e)

        move_count = _to_int_or_none(d.get("move_count"))
        last_fen = d.get("last_fen") or None
        if moves_data and (move_count is None or last_fen is None):
            if move_count is None:
                move_count = (len(moves_data) + 1) // 2
            if not last_fen and isinstance(moves_data[-1], dict):
                last_fen = _fen_after_move(
                    moves_data[-1].get("fen_before"),
                    moves_data[-1].get("uci"),
                )
        if move_count is None:
            move_count = move_count_from_pgn(pgn) or 0

        phase_accs: dict[str, dict[str, float | None]] = {
            "white": {"opening": None, "middlegame": None, "endgame": None},
            "black": {"opening": None, "middlegame": None, "endgame": None},
        }
        for color in ("white", "black"):
            c_dict = summary_dict.get(color, {}) if isinstance(summary_dict, dict) else {}
            c_tactics = c_dict.get("tactics", {}) if isinstance(c_dict, dict) else {}
            phase_map = c_tactics.get("phase_accuracies", {}) if isinstance(c_tactics, dict) else {}
            for phase in ("opening", "middlegame", "endgame"):
                val = d.get(f"{color}_{phase}_acc")
                if val is not None:
                    phase_accs[color][phase] = _to_float(val)
                elif isinstance(phase_map, dict):
                    phase_accs[color][phase] = _to_float(phase_map.get(phase))

        white_pieces_hung = _to_int_or_none(d.get("white_pieces_hung"))
        black_pieces_hung = _to_int_or_none(d.get("black_pieces_hung"))
        if white_pieces_hung is None:
            w_hang = (
                summary_dict.get("white", {}).get("tactics", {}).get("hanging_metrics", {})
                if isinstance(summary_dict, dict)
                else {}
            )
            white_pieces_hung = w_hang.get("total_hung", 0) if isinstance(w_hang, dict) else 0
        if black_pieces_hung is None:
            b_hang = (
                summary_dict.get("black", {}).get("tactics", {}).get("hanging_metrics", {})
                if isinstance(summary_dict, dict)
                else {}
            )
            black_pieces_hung = b_hang.get("total_hung", 0) if isinstance(b_hang, dict) else 0

        book_exit_ply = _to_int(d.get("book_exit_ply"))
        if not book_exit_ply and isinstance(summary_dict, dict):
            book_exit_ply = (
                summary_dict.get("white", {}).get("tactics", {}).get("book_exit_ply")
                or summary_dict.get("black", {}).get("tactics", {}).get("book_exit_ply")
                or 0
            )

        return {
            "id": gid,
            "white": white,
            "black": black,
            "result": result,
            "date": date_str,
            "event": event,
            "white_elo": d.get("white_elo") or None,
            "black_elo": d.get("black_elo") or None,
            "time_control": time_control,
            "speed_category": speed_category,
            "eco": d.get("eco") or None,
            "opening": d.get("opening") or None,
            "termination": d.get("termination") or None,
            "termination_mode": d.get("termination_mode") or None,
            "source": d.get("source") or "file",
            "starting_fen": d.get("starting_fen") or None,
            "chess960": _to_int(d.get("chess960")),
            "book_exit_ply": book_exit_ply,
            "white_opening_acc": phase_accs["white"]["opening"],
            "black_opening_acc": phase_accs["black"]["opening"],
            "white_middlegame_acc": phase_accs["white"]["middlegame"],
            "black_middlegame_acc": phase_accs["black"]["middlegame"],
            "white_endgame_acc": phase_accs["white"]["endgame"],
            "black_endgame_acc": phase_accs["black"]["endgame"],
            "white_pieces_hung": white_pieces_hung,
            "black_pieces_hung": black_pieces_hung,
            "white_brilliant_count": _to_int(d.get("white_brilliant_count")),
            "black_brilliant_count": _to_int(d.get("black_brilliant_count")),
            "white_great_count": _to_int(d.get("white_great_count")),
            "black_great_count": _to_int(d.get("black_great_count")),
            "move_count": move_count,
            "last_fen": last_fen,
            "analysis_status": _normalize_analysis_status(
                summary_dict, moves_data
            ),
            "is_favorite": _to_int(d.get("is_favorite")) and 1 or 0,
            "pgn": pgn,
            "summary_json": summary_json,
            "moves_json": moves_json,
            "timestamp": timestamp,
            "ai_summary": d.get("ai_summary") or None,
        }

    def _prepare_game_dict_params(self, d: dict[str, Any]) -> tuple:
        row = self._prepare_game_dict_row(d)
        return self._row_to_legacy_tuple(row)

    # ── Content-based duplicate protection ──────────────────────────────────

    @staticmethod
    def _content_record(row: dict[str, Any]) -> dict[str, Any]:
        pgn = str(row.get("pgn") or "")
        white = row.get("white") or ""
        black = row.get("black") or ""
        result = str(row.get("result") or "").strip()
        return {
            "id": str(row.get("id") or ""),
            "white": white,
            "black": black,
            "result": result,
            "date": row.get("date") or "",
            "pgn": pgn,
            "summary_json": row.get("summary_json"),
            "ai_summary": row.get("ai_summary"),
            "timestamp": row.get("timestamp"),
            "is_favorite": row.get("is_favorite", 0),
            "content": game_content_identity(white, black, result, pgn),
            "end_time": game_end_time(pgn),
            "game_date": game_date_value(pgn, str(row.get("date") or "")),
        }

    @staticmethod
    def _content_candidates(
        conn: sqlite3.Connection,
        cache: dict[tuple[str, str, str], list[dict[str, Any]]],
        record: dict[str, Any],
    ) -> list[dict[str, Any]]:
        key = (record["content"][0], record["content"][1], record["result"])
        if key in cache:
            return cache[key]
        raw_rows = conn.execute(
            "SELECT id, white, black, result, date, pgn, summary_json, "
            "ai_summary, timestamp, is_favorite FROM games "
            "WHERE LOWER(white) = ? AND LOWER(black) = ? AND TRIM(result) = ?",
            key,
        ).fetchall()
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
        candidates = [
            GamesRepo._content_record(dict(zip(columns, raw, strict=True)))
            for raw in raw_rows
        ]
        cache[key] = candidates
        return candidates

    @staticmethod
    def _existing_row_by_id(
        conn: sqlite3.Connection, game_id: str
    ) -> dict[str, Any] | None:
        raw = conn.execute(
            "SELECT id, white, black, result, date, pgn, summary_json, "
            "ai_summary, timestamp, is_favorite FROM games WHERE id = ?",
            (game_id,),
        ).fetchone()
        if raw is None:
            return None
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
        return GamesRepo._content_record(dict(zip(columns, raw, strict=True)))

    @staticmethod
    def _find_content_match(
        candidates: list[dict[str, Any]], record: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not record["pgn"].strip():
            return None
        for candidate in candidates:
            if same_game_content(
                candidate["content"],
                candidate["end_time"],
                candidate["game_date"],
                record["content"],
                record["end_time"],
                record["game_date"],
            ):
                return candidate
        return None

    @staticmethod
    def _cache_record(
        candidates: list[dict[str, Any]], record: dict[str, Any]
    ) -> None:
        candidates[:] = [c for c in candidates if c["id"] != record["id"]]
        candidates.append(record)

    @staticmethod
    def _analysis_state(row: dict[str, Any]) -> tuple[str, int]:
        summary: dict[str, Any] = {}
        raw = row.get("summary_json")
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    summary = parsed
            except (TypeError, ValueError):
                pass
        status = str(summary.get("analysis_status") or "")
        try:
            analyzed_moves = int(summary.get("analyzed_moves") or 0)
        except (TypeError, ValueError):
            analyzed_moves = 0
        return status, analyzed_moves

    @classmethod
    def _is_unanalyzed(cls, row: dict[str, Any]) -> bool:
        status, analyzed_moves = cls._analysis_state(row)
        return status == "not_started" or analyzed_moves == 0

    @classmethod
    def _has_analysis(cls, row: dict[str, Any]) -> bool:
        status, analyzed_moves = cls._analysis_state(row)
        return status in ("completed", "paused") or analyzed_moves > 0

    @staticmethod
    def _merge_into_existing(
        existing: dict[str, Any], new_row: dict[str, Any]
    ) -> dict[str, Any]:
        merged = dict(new_row)
        merged["id"] = existing["id"]
        if existing.get("is_favorite"):
            merged["is_favorite"] = 1
        if not merged.get("ai_summary") and existing.get("ai_summary"):
            merged["ai_summary"] = existing.get("ai_summary")
        return merged

    def save_games_bulk(self, items: list[Any], force_overwrite: bool = False) -> int:
        """
        Saves multiple game analyses or game dictionaries to the database
        inside a single transaction using named parameters.
        """
        if not items:
            return 0

        param_rows: list[dict[str, Any]] = []
        for item in items:
            try:
                if isinstance(item, dict):
                    param_rows.append(self._prepare_game_dict_row(item))
                elif isinstance(item, tuple) and len(item) >= 2:
                    ts = item[2] if len(item) > 2 else None
                    param_rows.append(
                        self._prepare_game_analysis_row(item[0], item[1], timestamp=ts)
                    )
                elif isinstance(item, GameAnalysis):
                    param_rows.append(self._prepare_game_analysis_row(item, item.pgn_content or ""))
            except Exception as exc:
                logger.error("Failed preparing game record in save_games_bulk: %s", exc)

        if not param_rows:
            return 0

        try:
            with self._get_connection() as conn:
                cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
                final_rows: dict[str, dict[str, Any]] = {}
                for row in param_rows:
                    record = self._content_record(row)
                    candidates = self._content_candidates(conn, cache, record)
                    match = self._find_content_match(candidates, record)
                    if match is not None:
                        if (
                            not force_overwrite
                            and self._is_unanalyzed(row)
                            and self._has_analysis(match)
                        ):
                            logger.info(
                                "Preserving existing analysis for game %s; skipping duplicate unanalyzed row",
                                match["id"],
                            )
                            continue
                        merged = self._merge_into_existing(match, row)
                        final_rows[str(merged["id"])] = merged
                        self._cache_record(
                            candidates, self._content_record(merged)
                        )
                        continue
                    if (
                        match is None
                        and not force_overwrite
                        and self._is_unanalyzed(row)
                    ):
                        existing = self._existing_row_by_id(
                            conn, str(row["id"])
                        )
                        if existing is not None and self._has_analysis(existing):
                            logger.info(
                                "Preserving existing analysis for game %s; skipping unanalyzed overwrite",
                                existing["id"],
                            )
                            continue
                    final_rows[str(row["id"])] = row
                    self._cache_record(candidates, record)

                rows_to_write = list(final_rows.values())
                if not rows_to_write:
                    return 0

                # Re-saving a game must never clear a favorite toggled separately;
                # also covers re-saves whose PGN changed enough to miss content match.
                ids = [str(row["id"]) for row in rows_to_write]
                existing_favorites: set[str] = set()
                for start in range(0, len(ids), 500):
                    chunk = ids[start : start + 500]
                    placeholders = ", ".join("?" for _ in chunk)
                    existing_favorites.update(
                        row[0]
                        for row in conn.execute(
                            "SELECT id FROM games WHERE is_favorite = 1 "
                            f"AND id IN ({placeholders})",
                            chunk,
                        ).fetchall()
                    )
                for row in rows_to_write:
                    if str(row.get("id")) in existing_favorites:
                        row["is_favorite"] = 1

                conn.executemany(INSERT_GAME_SQL, rows_to_write)
                conn.commit()
            logger.info("Successfully bulk-saved %d games to history.", len(rows_to_write))
            return len(rows_to_write)
        except Exception as e:
            logger.error("Failed to execute save_games_bulk: %s", e)
            return 0

    def save_game_rows_bulk(self, rows: list[dict[str, Any]]) -> int:
        """Insert CSV rows without overwriting any existing game.

        Returns the number of inserted rows. ``INSERT OR IGNORE`` skips known
        ids, while the content guard catches the same game imported with a
        different PGN header/date spelling.
        """
        if not rows:
            return 0
        prepared: list[dict[str, Any]] = []
        for row in rows:
            try:
                prepared.append(self._prepare_game_dict_row(row))
            except Exception as exc:
                logger.error("Failed preparing CSV game row: %s", exc)
        if not prepared:
            return 0

        with self._get_connection() as conn:
            cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            new_rows: list[dict[str, Any]] = []
            for row in prepared:
                record = self._content_record(row)
                candidates = self._content_candidates(conn, cache, record)
                if self._find_content_match(candidates, record) is not None:
                    continue
                new_rows.append(row)
                self._cache_record(candidates, record)
            before = conn.total_changes
            if new_rows:
                conn.executemany(INSERT_GAME_IGNORE_SQL, new_rows)
            conn.commit()
            return conn.total_changes - before

    def save_unanalyzed_games_bulk(
        self, games: list[GameAnalysis]
    ) -> tuple[int, int]:
        """Insert stubs without an analysis pass; existing rows are untouched."""
        if not games:
            return 0, 0
        rows = [
            self._prepare_game_analysis_row(
                game, game.pgn_content or ""
            )
            for game in games
        ]
        with self._get_connection() as conn:
            cache: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            new_rows: list[dict[str, Any]] = []
            for row in rows:
                record = self._content_record(row)
                candidates = self._content_candidates(conn, cache, record)
                if self._find_content_match(candidates, record) is not None:
                    continue
                new_rows.append(row)
                self._cache_record(candidates, record)
            before = conn.total_changes
            if new_rows:
                conn.executemany(INSERT_GAME_IGNORE_SQL, new_rows)
            conn.commit()
            inserted = conn.total_changes - before
        return inserted, len(rows) - inserted

    def save_game(
        self,
        game_analysis: GameAnalysis,
        pgn_content: str,
        force_overwrite: bool = False,
    ) -> None:
        """Saves a completed or partial game analysis to the history."""
        self.save_games_bulk([(game_analysis, pgn_content)], force_overwrite=force_overwrite)

    def save_ai_summary(self, game_id: str, text: str) -> None:
        """
        Stores the generated full-game report on an existing game row.

        The report is produced long after the analysis was saved, so it is a
        targeted UPDATE rather than a re-save of the whole game.
        """
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("UPDATE games SET ai_summary = ? WHERE id = ?", (text, game_id))
                conn.commit()
            logger.debug("Stored AI summary for game %s", game_id)
        except Exception as e:
            logger.error("Failed to store AI summary for game %s: %s", game_id, e)

    def get_all_game_ids(self) -> set[str]:
        """Returns a set of all game IDs currently in the database."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT id FROM games")
                return {row[0] for row in cursor.fetchall()}
        except Exception as e:
            logger.error("Failed to fetch game IDs: %s", e)
            return set()

    def get_game_identity_keys(self) -> set[tuple]:
        """Return keys for 'already in history', including move-content keys."""
        try:
            with self._get_connection() as conn:
                rows = conn.execute(
                    "SELECT date, white, black, result, pgn FROM games"
                ).fetchall()
            keys: set[tuple] = {game_identity_key(*row[:4]) for row in rows}
            for _date, white, black, result, pgn in rows:
                if pgn:
                    keys.add(
                        game_content_identity(white, black, result, pgn)
                    )
            return keys
        except Exception as e:
            logger.error("Failed to fetch game identity keys: %s", e)
            return set()

    def get_all_games(self, limit: int | None = None) -> list[dict[str, Any]]:
        """Returns a list of all games (metadata + summary) sorted by timestamp desc."""
        games = []
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()

                if limit is not None:
                    cursor.execute(
                        "SELECT * FROM games ORDER BY timestamp DESC LIMIT ?", (int(limit),)
                    )
                else:
                    cursor.execute("SELECT * FROM games ORDER BY timestamp DESC")
                rows = cursor.fetchall()

                for row in rows:
                    games.append(dict(row))
        except Exception as e:
            logger.error("Failed to fetch games from history: %s", e)

        return games

    def get_puzzle_corpus_signature(self) -> tuple[int, int, int, int, float, int]:
        """Fast integer/timestamp aggregate for puzzle index cache validation."""
        query = """
            SELECT
                COUNT(*),
                COALESCE(SUM(CASE WHEN COALESCE(analysis_status, '') NOT IN ('not_started', 'unanalyzed') THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN COALESCE(analysis_status, '') IN ('not_started', 'unanalyzed') THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN COALESCE(analysis_status, '') = 'completed' THEN 1 ELSE 0 END), 0),
                COALESCE(MAX(timestamp), 0.0),
                COALESCE(SUM(COALESCE(move_count, 0)), 0)
            FROM games
        """
        try:
            with self._get_connection() as conn:
                row = conn.execute(query).fetchone()
            if row:
                return (
                    int(row[0]),
                    int(row[1]),
                    int(row[2]),
                    int(row[3]),
                    float(row[4]),
                    int(row[5]),
                )
        except Exception as e:
            logger.error("Failed to compute puzzle corpus signature: %s", e)
        return (0, 0, 0, 0, 0.0, 0)

    def get_games_for_puzzles(
        self,
        *,
        game_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Return analyzed games with only the columns needed for puzzle extraction.

        Skips ``pgn``, ``ai_summary``, and unanalyzed rows to avoid loading
        full library blobs on every open.
        """
        cols = (
            "id, white, black, date, timestamp, chess960, source, opening, "
            "analysis_status, moves_json, summary_json"
        )
        where = "WHERE COALESCE(analysis_status, '') NOT IN ('not_started', 'unanalyzed')"
        params: list[Any] = []
        if game_id is not None:
            where += " AND id = ?"
            params.append(str(game_id))
        query = f"SELECT {cols} FROM games {where} ORDER BY timestamp DESC"
        games: list[dict[str, Any]] = []
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute(query, params).fetchall()
                games = [dict(row) for row in rows]
        except Exception as e:
            logger.error("Failed to fetch games for puzzles: %s", e)
        return games

    def get_game_summaries(self, limit: int | None = None) -> list[dict[str, Any]]:
        """
        Lightweight projection returning game metadata, summary_json, and metrics
        WITHOUT heavy moves_json or pgn payloads.
        Optimized for history tables and high-scale list rendering.
        """
        games = []
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()

                query = f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games ORDER BY timestamp DESC"
                if limit is not None:
                    query += " LIMIT ?"
                    cursor.execute(query, (int(limit),))
                else:
                    cursor.execute(query)
                rows = cursor.fetchall()

                for row in rows:
                    games.append(dict(row))
        except Exception as e:
            logger.error("Failed to fetch game summaries: %s", e)

        return games

    def count_games(self, query: GameQuery) -> int:
        """Total rows matching ``query`` (filters only; paging ignored)."""
        where, params = build_filters(query)
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(f"SELECT COUNT(*) FROM games{where}", params)
            row = cursor.fetchone()
        return int(row[0]) if row else 0

    def fetch_games_page(self, query: GameQuery) -> list[dict[str, Any]]:
        """One page of light game rows (metadata + summary, never pgn/moves)."""
        where, params = build_filters(query)
        payload = dict(params)
        payload["limit"] = max(1, int(query.limit))
        payload["offset"] = max(0, int(query.offset))
        sql = (
            f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games{where} "
            f"ORDER BY {build_order_by(query)} LIMIT :limit OFFSET :offset"
        )
        games: list[dict[str, Any]] = []
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(sql, payload)
            games = [dict(row) for row in cursor.fetchall()]
            attach_tags(conn, games)
        return games

    @staticmethod
    def _cursor_where(
        query: GameQuery,
        cursor: GameCursor,
        *,
        before: bool,
    ) -> tuple[str, dict[str, Any]]:
        where, params = build_filters(query)
        predicate, cursor_params = _page_comparison_sql(
            query, cursor, before=before
        )
        combined = f"({predicate})"
        if where:
            combined = f"{where} AND ({predicate})"
        else:
            combined = f" WHERE ({predicate})"
        params.update(cursor_params)
        return combined, params

    @staticmethod
    def _reverse_order_by(query: GameQuery) -> str:
        return ", ".join(
            f"{column} {'ASC' if direction == 'DESC' else 'DESC'}"
            for column, direction in sort_fields(query)
        )

    def _fetch_cursor_rows(
        self,
        conn: sqlite3.Connection,
        query: GameQuery,
        *,
        cursor: GameCursor | None,
        before: bool,
        limit: int,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {}
        if cursor is None:
            where, params = build_filters(query)
            order = (
                self._reverse_order_by(query)
                if before
                else build_order_by(query)
            )
        else:
            where, params = self._cursor_where(query, cursor, before=before)
            order = (
                self._reverse_order_by(query)
                if before
                else build_order_by(query)
            )
        sql = (
            f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games{where} "
            f"ORDER BY {order} LIMIT :page_limit"
        )
        params["page_limit"] = max(1, int(limit))
        rows = [dict(row) for row in conn.execute(sql, params).fetchall()]
        if before:
            rows.reverse()
        return rows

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
        """Fetch one stable keyset page, optionally around an anchor row.

        ``first`` starts at the first row, ``after`` loads older rows,
        ``before`` loads newer rows for scrolling back up, and ``around``
        rebuilds a window containing a known game so refresh never jumps to
        the top of the archive. Counts and rows share one read transaction.
        """
        if mode not in {"first", "after", "before", "around"}:
            mode = "first"
        if cursor is not None and not cursor.matches(query):
            mode = "first"
            cursor = None
        if mode == "around" and not anchor_id:
            mode = "first"

        limit = max(1, int(query.limit))
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN")
            try:
                total = None
                aux_total = None
                if include_total:
                    where, params = build_filters(query)
                    row = conn.execute(
                        f"SELECT COUNT(*) FROM games{where}", params
                    ).fetchone()
                    total = int(row[0]) if row else 0
                if include_aux_total:
                    aux_row = conn.execute(
                        "SELECT COUNT(*) FROM games WHERE "
                        "COALESCE(analysis_status, '') IN "
                        f"({_BATCHABLE_STATUS_SQL})"
                    ).fetchone()
                    aux_total = int(aux_row[0]) if aux_row else 0

                if mode == "around" and anchor_id:
                    where, params = build_filters(query)
                    anchor_where = " WHERE id = :anchor_id"
                    if where:
                        anchor_where += f" AND ({where.removeprefix(' WHERE ')})"
                    anchor_params = dict(params)
                    anchor_params["anchor_id"] = anchor_id
                    anchor_row = conn.execute(
                        f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games"
                        f"{anchor_where}",
                        anchor_params,
                    ).fetchone()
                    if anchor_row is None:
                        return self._finish_first_page(
                            conn,
                            query,
                            limit,
                            total,
                            aux_total,
                            anchor_found=False,
                        )

                    anchor = dict(anchor_row)
                    anchor_cursor = sort_key_from_row(query, anchor)
                    older_raw = self._fetch_cursor_rows(
                        conn,
                        query,
                        cursor=anchor_cursor,
                        before=False,
                        limit=limit + 1,
                    )
                    has_older = len(older_raw) > limit
                    older = older_raw[:limit]

                    newer_raw = self._fetch_cursor_rows(
                        conn,
                        query,
                        cursor=anchor_cursor,
                        before=True,
                        limit=limit + 1,
                    )
                    has_newer = len(newer_raw) > limit
                    newer = newer_raw[1:] if has_newer else newer_raw

                    rows = [*newer, anchor, *older]
                    attach_tags(conn, rows)
                    return GamePage(
                        rows=tuple(rows),
                        total=total,
                        aux_total=aux_total,
                        first_cursor=sort_key_from_row(query, rows[0]),
                        next_cursor=(
                            sort_key_from_row(query, rows[-1])
                            if older
                            else anchor_cursor
                        ),
                        has_older=has_older,
                        has_newer=has_newer,
                        anchor_found=True,
                    )

                if mode == "before" and cursor is not None:
                    raw = self._fetch_cursor_rows(
                        conn,
                        query,
                        cursor=cursor,
                        before=True,
                        limit=limit + 1,
                    )
                    has_newer = len(raw) > limit
                    rows = raw[1:] if has_newer else raw
                    attach_tags(conn, rows)
                    return GamePage(
                        rows=tuple(rows),
                        total=total,
                        aux_total=aux_total,
                        first_cursor=(
                            sort_key_from_row(query, rows[0]) if rows else None
                        ),
                        next_cursor=(
                            sort_key_from_row(query, rows[-1]) if rows else None
                        ),
                        has_older=False,
                        has_newer=has_newer,
                    )

                if mode == "after" and cursor is not None:
                    raw = self._fetch_cursor_rows(
                        conn,
                        query,
                        cursor=cursor,
                        before=False,
                        limit=limit + 1,
                    )
                    has_older = len(raw) > limit
                    rows = raw[:limit]
                    attach_tags(conn, rows)
                    return GamePage(
                        rows=tuple(rows),
                        total=total,
                        aux_total=aux_total,
                        first_cursor=(
                            sort_key_from_row(query, rows[0]) if rows else None
                        ),
                        next_cursor=(
                            sort_key_from_row(query, rows[-1]) if rows else None
                        ),
                        has_older=has_older,
                        has_newer=False,
                    )

                return self._finish_first_page(
                    conn,
                    query,
                    limit,
                    total,
                    aux_total,
                    anchor_found=False,
                )
            finally:
                conn.rollback()

    def _finish_first_page(
        self,
        conn: sqlite3.Connection,
        query: GameQuery,
        limit: int,
        total: int | None,
        aux_total: int | None,
        *,
        anchor_found: bool,
    ) -> GamePage:
        raw = self._fetch_cursor_rows(
            conn,
            query,
            cursor=None,
            before=False,
            limit=limit + 1,
        )
        has_older = len(raw) > limit
        rows = raw[:limit]
        attach_tags(conn, rows)
        return GamePage(
            rows=tuple(rows),
            total=total,
            aux_total=aux_total,
            first_cursor=sort_key_from_row(query, rows[0]) if rows else None,
            next_cursor=sort_key_from_row(query, rows[-1]) if rows else None,
            has_older=has_older,
            has_newer=False,
            anchor_found=anchor_found,
        )

    def iter_games_for_export(
        self, query: GameQuery, batch_size: int = 100
    ) -> Iterator[dict[str, Any]]:
        """Yield matching full game rows in bounded batches and the requested order."""
        where, params = build_filters(query)
        sql = f"SELECT * FROM games{where} ORDER BY {build_order_by(query)}"
        size = max(1, int(batch_size))
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(sql, params)
            while rows := cursor.fetchmany(size):
                yield from (dict(row) for row in rows)

    def fetch_game_row(self, game_id: str) -> dict[str, Any] | None:
        """Light row for one game, used to refresh a single list row in place."""
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games WHERE id = ?",
                (game_id,),
            )
            row = cursor.fetchone()
            if row is None:
                return None
            result = dict(row)
            attach_tags(conn, [result])
            return result

    def fetch_game_rows_by_ids(self, game_ids: list[str]) -> list[dict[str, Any]]:
        """Return light rows for ``game_ids`` in the caller's order.

        Used by History batch selection and confirmation so the UI never
        hydrates moves or PGN for games that are only being counted.
        """
        ordered = [str(game_id) for game_id in game_ids if game_id]
        if not ordered:
            return []
        placeholders = ", ".join("?" for _ in ordered)
        with self._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                f"SELECT {_LIGHT_GAME_COLS_SQL} FROM games "
                f"WHERE id IN ({placeholders})",
                ordered,
            )
            rows = [dict(row) for row in cursor.fetchall()]
            attach_tags(conn, rows)
            by_id = {row["id"]: row for row in rows}
        return [by_id[game_id] for game_id in ordered if game_id in by_id]

    def get_games_for_users(
        self,
        usernames: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Returns games where either white or black player matches one of the usernames."""
        if not usernames:
            return []

        games = []
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()

                placeholders = ",".join(["?"] * len(usernames))
                lower_usernames = [u.lower() for u in usernames]
                params: list[Any] = lower_usernames + lower_usernames

                query = f"""
                    SELECT * FROM games
                    WHERE LOWER(white) IN ({placeholders})
                       OR LOWER(black) IN ({placeholders})
                    ORDER BY timestamp DESC
                """
                if limit is not None:
                    query += " LIMIT ?"
                    params.append(int(limit))

                cursor.execute(query, params)
                rows = cursor.fetchall()

                for row in rows:
                    games.append(dict(row))
        except Exception as e:
            logger.error("Failed to fetch user games: %s", e)

        return games

    def get_games_for_stats(
        self,
        usernames: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        """Return light, analyzed game rows for metrics aggregation.

        PGN and move payloads are deliberately excluded: metrics read the
        per-game summary, and loading the blobs for every imported row made the
        dashboard scale with the whole library. Explicitly unanalyzed rows are
        filtered in SQL so they never reach the Python aggregator.
        """
        if not usernames:
            return []

        placeholders = ",".join(["?"] * len(usernames))
        lower_usernames = [u.lower() for u in usernames]
        # Prune opponent-only tactics and unused fact/missed lists in SQLite
        # when summary_json holds both sides, halving decoded JSON size.
        params: list[Any] = lower_usernames * 6
        query = f"""
            SELECT {_STATS_BASE_COLS_SQL},
                CASE
                    WHEN summary_json IS NULL
                      OR summary_json = ''
                      OR NOT json_valid(summary_json)
                      OR json_type(summary_json, '$.white') != 'object'
                      OR json_type(summary_json, '$.black') != 'object'
                        THEN summary_json
                    WHEN LOWER(white) IN ({placeholders})
                     AND NOT (LOWER(black) IN ({placeholders}))
                        THEN json_object(
                            'analysis_status', json_extract(summary_json, '$.analysis_status'),
                            'analyzed_moves', json_extract(summary_json, '$.analyzed_moves'),
                            'white', json_remove(
                                json_extract(summary_json, '$.white'),
                                '$.tactics.tactic_facts',
                                '$.tactics.missed_tactics_details'
                            )
                        )
                    WHEN LOWER(black) IN ({placeholders})
                     AND NOT (LOWER(white) IN ({placeholders}))
                        THEN json_object(
                            'analysis_status', json_extract(summary_json, '$.analysis_status'),
                            'analyzed_moves', json_extract(summary_json, '$.analyzed_moves'),
                            'black', json_remove(
                                json_extract(summary_json, '$.black'),
                                '$.tactics.tactic_facts',
                                '$.tactics.missed_tactics_details'
                            )
                        )
                    ELSE json_remove(
                        summary_json,
                        '$.white.tactics.tactic_facts',
                        '$.white.tactics.missed_tactics_details',
                        '$.black.tactics.tactic_facts',
                        '$.black.tactics.missed_tactics_details'
                    )
                END AS summary_json
            FROM games
            WHERE (LOWER(white) IN ({placeholders})
               OR LOWER(black) IN ({placeholders})
               OR source = 'chessAnalyzer')
              AND COALESCE(analysis_status, '') NOT IN ('not_started', 'unanalyzed')
            ORDER BY timestamp DESC
        """
        if limit is not None:
            query += " LIMIT ?"
            params.append(int(limit))

        games: list[dict[str, Any]] = []
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute(query, params)
                games = [dict(row) for row in cursor.fetchall()]
        except Exception as e:
            logger.error("Failed to fetch stats games: %s", e)
        return games

    def set_favorite(self, game_id: str, favorite: bool) -> bool:
        """Persist one game's favorite toggle without rewriting the full row."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute(
                    "UPDATE games SET is_favorite = ? WHERE id = ?",
                    (1 if favorite else 0, str(game_id)),
                )
                conn.commit()
                return cursor.rowcount > 0
        except Exception as e:
            logger.error("Failed to update favorite for %s: %s", game_id, e)
            return False

    def delete_game(self, game_id: str) -> None:
        """Delete a game and prune it from the persisted analysis queue."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM games WHERE id = ?", (game_id,))
                cursor.execute(
                    "DELETE FROM game_tags WHERE game_id = ?", (game_id,)
                )
                cursor.execute(
                    "DELETE FROM analysis_batch_items WHERE game_id = ?", (game_id,)
                )
                conn.commit()
            logger.info("Game deleted from history: %s", game_id)
        except Exception as e:
            logger.error("Failed to delete game from history: %s", e)

    def get_game(self, game_id: str) -> dict[str, Any] | None:
        """Retrieves a single game record."""
        try:
            with self._get_connection() as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM games WHERE id = ?", (game_id,))
                row = cursor.fetchone()

                if row:
                    result = dict(row)
                    attach_tags(conn, [result])
                    return result
            return None
        except Exception as e:
            logger.error("Failed to get game %s: %s", game_id, e)
            return None

    def get_game_analysis(self, game_id: str) -> GameAnalysis | None:
        """Retrieves a single game record as a fully-hydrated GameAnalysis object."""
        row_dict = self.get_game(game_id)
        if not row_dict:
            return None
        return self.row_to_game_analysis(row_dict)

    def row_to_game_analysis(
        self, g_dict: dict[str, Any], *, for_export: bool = False
    ) -> GameAnalysis:
        from src.backend.domain.termination import detect_termination
        from src.backend.storage.models import GameMetadata, MoveAnalysis
        from src.backend.storage.pgn_parser import PGNParser

        stored_speed = g_dict.get("speed_category")
        stored_term = g_dict.get("termination")
        stored_term_mode = g_dict.get("termination_mode")

        metadata = GameMetadata(
            white=g_dict.get("white", ""),
            black=g_dict.get("black", ""),
            result=g_dict.get("result", "*"),
            date=g_dict.get("date", ""),
            event=g_dict.get("event", ""),
            white_elo=g_dict.get("white_elo"),
            black_elo=g_dict.get("black_elo"),
            time_control=g_dict.get("time_control"),
            eco=g_dict.get("eco"),
            opening=g_dict.get("opening"),
            termination=stored_term,
            termination_mode=stored_term_mode,
            termination_description=stored_term,
            starting_fen=g_dict.get("starting_fen"),
            speed_category=stored_speed,
            source=g_dict.get("source", "file"),
            chess960=bool(g_dict.get("chess960", 0)),
            move_count=_to_int_or_none(g_dict.get("move_count")),
            last_fen=g_dict.get("last_fen") or None,
        )
        if not metadata.speed_category:
            metadata.speed_category = PGNParser.detect_speed_category(
                metadata.time_control, metadata.event
            )

        summary = {}
        if not for_export and g_dict.get("summary_json"):
            try:
                summary = json.loads(g_dict["summary_json"])
            except (json.JSONDecodeError, TypeError, ValueError):
                pass

        moves = []
        if g_dict.get("moves_json"):
            try:
                moves_data = json.loads(g_dict["moves_json"])
                moves = [MoveAnalysis.from_dict(md) for md in moves_data if isinstance(md, dict)]
            except Exception as e:
                logger.error("Failed to parse moves_json: %s", e)

        # Export already has the stored PGN and does not annotate unanalyzed
        # rows, so the full-game fallback parse is unnecessary there.
        if not moves and not for_export and g_dict.get("pgn"):
            try:
                parsed_games = PGNParser.parse_pgn_text(g_dict["pgn"])
                if parsed_games:
                    moves = parsed_games[0].moves
            except Exception as e:
                logger.error("Failed to parse pgn: %s", e)

        if for_export:
            metadata.termination_description = metadata.termination
        else:
            # The detector is the canonical History description. Keep the raw
            # PGN/API header for export unless it is empty or generic.
            term_mode, term_desc = detect_termination(
                headers={
                    "Result": metadata.result,
                    "White": metadata.white,
                    "Black": metadata.black,
                    "Termination": metadata.termination or "",
                },
                moves=moves,
                starting_fen=metadata.starting_fen,
                chess960=metadata.chess960,
            )
            metadata.termination_mode = term_mode
            metadata.termination = _canonical_termination(
                term_mode, term_desc, metadata.termination
            )
            metadata.termination_description = term_desc

        return GameAnalysis(
            game_id=g_dict["id"],
            metadata=metadata,
            pgn_content=g_dict.get("pgn", ""),
            summary=summary,
            moves=moves,
            ai_summary=g_dict.get("ai_summary") or None,
            is_favorite=bool(g_dict.get("is_favorite", 0)),
            tags=tuple(g_dict.get("tags", ()) or ()),
        )

    _row_to_game_analysis = row_to_game_analysis

    def game_exists(self, game_id: str) -> bool:
        """Checks if a game with the given ID already exists."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT 1 FROM games WHERE id = ?", (game_id,))
                return cursor.fetchone() is not None
        except Exception as e:
            logger.error("Failed to check game existence: %s", e)
            return False

    def clear_history(self) -> None:
        """Clear all games and any persisted batch queue, then vacuum."""
        try:
            with self._get_connection() as conn:
                cursor = conn.cursor()
                cursor.execute("DELETE FROM analysis_batch_items")
                cursor.execute("DELETE FROM analysis_batches")
                cursor.execute("DELETE FROM game_tags")
                cursor.execute("DELETE FROM tags")
                cursor.execute("DELETE FROM games")
                conn.commit()
                cursor.execute("VACUUM")
            logger.info("Game history and batch queue cleared; database vacuumed.")
        except Exception as e:
            logger.error("Failed to clear history: %s", e)
