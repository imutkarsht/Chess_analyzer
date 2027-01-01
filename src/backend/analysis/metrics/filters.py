"""
Game filtering and user color resolution module.
Filters games by user color, speed/time format, data source, and date range.
"""

from __future__ import annotations

import datetime
import json
import time
from collections.abc import Callable, Iterable
from typing import Any

from src.backend.analysis.metrics.constants import VALID_DATE_FILTERS
from src.utils.logger import logger
from src.utils.time_control import classify_time_control

_DATE_FILTER_SECONDS: dict[str, float] = {
    "Last 24 Hours": 86400.0,
    "Last 7 Days": 7 * 86400.0,
    "Last 30 Days": 30 * 86400.0,
    "Last 90 Days": 90 * 86400.0,
}


def extract_game_timestamp(game: dict[str, Any]) -> float | None:
    """Extract a Unix epoch timestamp from a game record."""
    ts = game.get("timestamp")
    if ts is not None:
        try:
            return float(ts)
        except (ValueError, TypeError):
            pass

    date_str = str(game.get("date") or "").strip()
    if date_str:
        try:
            d_clean = date_str.replace(".", "-")
            if len(d_clean) >= 10:
                dt = datetime.datetime.strptime(d_clean[:10], "%Y-%m-%d").replace(
                    tzinfo=datetime.timezone.utc
                )
                return dt.timestamp()
            elif len(d_clean) >= 4 and d_clean[:4].isdigit():
                dt = datetime.datetime(int(d_clean[:4]), 1, 1, tzinfo=datetime.timezone.utc)
                return dt.timestamp()
        except (ValueError, TypeError) as exc:
            logger.debug("Failed parsing date string '%s': %s", date_str, exc)

    return None


def _within_date(date_filter: str, ts: float | None, now: float | None = None) -> bool:
    """Check if the timestamp falls within the specified date filter."""
    if date_filter == "All Time" or not date_filter:
        return True

    if date_filter not in VALID_DATE_FILTERS:
        logger.warning("Unrecognized date_filter '%s'; rejecting game", date_filter)
        return False

    if ts is None:
        return False

    current_time = now if now is not None else time.time()

    if date_filter in _DATE_FILTER_SECONDS:
        max_age = _DATE_FILTER_SECONDS[date_filter]
        return (current_time - ts) <= max_age

    if date_filter == "This Year":
        try:
            game_year = time.localtime(ts).tm_year
            current_year = time.localtime(current_time).tm_year
            return game_year == current_year
        except (ValueError, OverflowError):
            return False

    return False


def resolve_user_side(
    white: str | None,
    black: str | None,
    usernames: Iterable[str],
) -> str | None:
    """
    Determine whether the tracked user was playing White or Black.

    Names are stripped and casefolded on both sides so PGN headers and saved
    usernames agree regardless of spacing or case. Returns ``'white'``,
    ``'black'``, or ``None`` when neither side matches.
    """
    normalized = {
        str(name).strip().casefold() for name in usernames if str(name).strip()
    }
    white_name = (white or "").strip().casefold()
    if white_name and white_name in normalized:
        return "white"
    black_name = (black or "").strip().casefold()
    if black_name and black_name in normalized:
        return "black"
    return None


def get_user_color(
    game: dict[str, Any],
    usernames: list[str] | set[str] | frozenset[str],
) -> str | None:
    """Resolve the tracked user's side from a flat game record."""
    return resolve_user_side(game.get("white"), game.get("black"), usernames)


def parse_summary_json(raw_summary: Any) -> dict[str, Any] | None:
    """Decode ``summary_json`` into a dict once, returning None if absent/invalid."""
    if not raw_summary:
        return None
    if isinstance(raw_summary, dict):
        return raw_summary
    try:
        parsed = json.loads(raw_summary)
    except (json.JSONDecodeError, TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def is_analyzed_game(
    game: dict[str, Any],
    parsed_summary: dict[str, Any] | None = None,
) -> bool:
    """Return False for rows explicitly stored as not started.

    Uses the ``analysis_status`` SQLite column when present so filtering does not
    decode ``summary_json`` before ``GameRecord.from_dict``. Missing/legacy
    summaries keep contributing.
    """
    column_status = str(game.get("analysis_status") or "").strip().lower()
    if column_status in ("not_started", "unanalyzed"):
        return False
    if column_status in ("completed", "paused"):
        return True

    summary = (
        parsed_summary
        if parsed_summary is not None
        else parse_summary_json(game.get("summary_json"))
    )
    if summary is None:
        return True

    status = str(summary.get("analysis_status") or "").strip().lower()
    if status in ("not_started", "unanalyzed"):
        return False
    if status in ("completed", "paused"):
        return True

    for color in ("white", "black"):
        side = summary.get(color)
        if isinstance(side, dict):
            try:
                if float(side.get("accuracy") or 0) > 0:
                    return True
            except (TypeError, ValueError):
                pass

    analyzed_moves = summary.get("analyzed_moves")
    if analyzed_moves is not None:
        try:
            return int(analyzed_moves) > 0
        except (TypeError, ValueError):
            return True
    return True


def matches_filters(
    game: dict[str, Any],
    user_color: str | None,
    color_filter: str = "All Colors",
    format_filter: str = "All Formats",
    source_filter: str = "All Sources",
    date_filter: str = "All Time",
    now: float | None = None,
) -> bool:
    """Determine if a game matches user-selected criteria."""
    # 0. User identity validation
    if user_color is None or user_color not in ("white", "black"):
        return False

    # 1. Color filter
    if color_filter == "White" and user_color != "white":
        return False
    if color_filter == "Black" and user_color != "black":
        return False

    # 2. Format / Time Control filter
    is_960 = bool(game.get("chess960", 0))
    if format_filter == "Freestyle (Chess960)":
        if not is_960:
            return False
    else:
        if is_960 and format_filter != "All Formats":
            return False

        if format_filter != "All Formats":
            speed = (game.get("speed_category") or "").strip()
            if not speed:
                speed = classify_time_control(
                    game.get("time_control"),
                    game.get("event"),
                    default="Blitz",
                )
            if speed.lower() != format_filter.lower():
                return False

    # 3. Source filter
    if source_filter != "All Sources":
        src = (game.get("source") or "file").lower()
        target = source_filter.lower()
        if "analyzer" in target:
            if src != "chessanalyzer":
                return False
        elif "chess" in target and "lichess" not in target:
            if (
                "lichess" in src
                or src == "chessanalyzer"
                or not ("chesscom" in src or "chess.com" in src or src == "chess")
            ):
                return False
        elif "lichess" in target:
            if "lichess" not in src:
                return False
        elif "file" in target and src not in ("file", "pgn", "local", "text"):
            return False

    # 4. Date Range filter
    if date_filter != "All Time":
        ts = extract_game_timestamp(game)
        if not _within_date(date_filter, ts, now=now):
            return False

    return True


def filter_games(
    games: list[dict[str, Any]],
    usernames: list[str] | set[str],
    color_filter: str = "All Colors",
    format_filter: str = "All Formats",
    source_filter: str = "All Sources",
    date_filter: str = "All Time",
    should_cancel: Callable[[], bool] | None = None,
    *,
    parsed_summaries: dict[int, dict[str, Any]] | None = None,
    include_engine_games: bool = False,
) -> list[tuple[dict[str, Any], str]]:
    """Filter raw games by user-specified criteria, returning tuples of (game, user_color)."""
    usernames_lower = {u.lower() for u in usernames}
    now = time.time()
    matched: list[tuple[dict[str, Any], str]] = []

    for index, g in enumerate(games):
        if should_cancel is not None and index % 256 == 0 and should_cancel():
            return []
        is_engine_game = (g.get("source") or "") == "chessAnalyzer"
        if is_engine_game and not include_engine_games:
            continue
        column_status = str(g.get("analysis_status") or "").strip().lower()
        parsed_summary: dict[str, Any] | None = None
        if column_status not in ("not_started", "unanalyzed", "completed", "paused"):
            parsed_summary = parse_summary_json(g.get("summary_json"))
        if not is_analyzed_game(g, parsed_summary=parsed_summary):
            continue
        effective_usernames = (
            usernames_lower | {"you"} if is_engine_game else usernames_lower
        )
        user_color = get_user_color(g, effective_usernames)
        if user_color is None:
            continue
        if matches_filters(
            g,
            user_color,
            color_filter=color_filter,
            format_filter=format_filter,
            source_filter=source_filter,
            date_filter=date_filter,
            now=now,
        ):
            if parsed_summaries is not None and parsed_summary is not None:
                parsed_summaries[id(g)] = parsed_summary
            matched.append((g, user_color))

    return matched
