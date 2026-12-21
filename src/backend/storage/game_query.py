"""Declarative game-history queries shared by the repo and the history view.

Filtering and ordering used to live in Python over a fully loaded table, which
does not scale past a few hundred games and duplicated the column names in the
UI. A single frozen query object keeps the SQL builder, the page size and the
view state in sync, and makes every filter combination unit-testable without a
database.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from src.backend.models.analysis_batch import BATCHABLE_GAME_STATUSES

# Columns searched by the free-text box. Kept lowercase for LOWER(col) matching.
SEARCH_COLUMNS: tuple[str, ...] = ("white", "black", "event", "opening", "eco", "date")

RESULT_WIN = "win"
RESULT_LOSS = "loss"
RESULT_DRAW = "draw"
_RESULTS = frozenset({RESULT_WIN, RESULT_LOSS, RESULT_DRAW})

ANALYSIS_ANALYZED = "analyzed"
ANALYSIS_UNANALYZED = "unanalyzed"
ANALYSIS_PAUSED = "paused"
ANALYSIS_FILTERS = frozenset(
    {ANALYSIS_ANALYZED, ANALYSIS_UNANALYZED, ANALYSIS_PAUSED}
)

OWNERSHIP_MINE = "mine"
OWNERSHIP_OTHER = "other"
OWNERSHIP_FILTERS = frozenset({OWNERSHIP_MINE, OWNERSHIP_OTHER})
FAVORITE_ONLY = "favorites"
TAG_MATCH_ALL = "all"
TAG_MATCH_ANY = "any"

_BATCHABLE_STATUS_SQL = ", ".join(
    f"'{status}'" for status in BATCHABLE_GAME_STATUSES
)

# Every sort finishes with the unique game id, so a sort key is also a stable
# keyset cursor. Keep this as the single source for SQL and cursor comparison.
SORT_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "newest": (("timestamp", "DESC"), ("id", "DESC")),
    "oldest": (("timestamp", "ASC"), ("id", "DESC")),
    "most_moves": (
        ("move_count", "DESC"),
        ("timestamp", "DESC"),
        ("id", "DESC"),
    ),
    "fewest_moves": (
        ("move_count", "ASC"),
        ("timestamp", "DESC"),
        ("id", "DESC"),
    ),
}
SORTS: dict[str, str] = {
    key: ", ".join(f"{column} {direction}" for column, direction in fields)
    for key, fields in SORT_FIELDS.items()
}
DEFAULT_SORT = "newest"


def normalized_sort(query: GameQuery) -> str:
    """Return the whitelisted sort key used by a query."""
    key = (query.sort or "").strip().lower()
    return key if key in SORT_FIELDS else DEFAULT_SORT


def sort_fields(query: GameQuery) -> tuple[tuple[str, str], ...]:
    """Return ``(column, direction)`` pairs for a query's order."""
    return SORT_FIELDS[normalized_sort(query)]


@dataclass(frozen=True)
class GameCursor:
    """Opaque keyset position: the sort key of one boundary row."""

    sort: str = DEFAULT_SORT
    values: tuple[Any, ...] = ()

    def matches(self, query: GameQuery) -> bool:
        return self.sort == normalized_sort(query) and len(self.values) == len(
            SORT_FIELDS[self.sort]
        )


@dataclass(frozen=True)
class GamePage:
    """One cursor-paginated page plus enough boundary data for the next one."""

    rows: tuple[Any, ...] = ()
    total: int | None = None
    aux_total: int | None = None
    first_cursor: GameCursor | None = None
    next_cursor: GameCursor | None = None
    has_older: bool = False
    has_newer: bool = False
    anchor_found: bool = False


def sort_key_from_row(query: GameQuery, row: dict[str, Any]) -> GameCursor:
    """Build a cursor from one light game row."""
    fields = sort_fields(query)
    return GameCursor(
        sort=normalized_sort(query),
        values=tuple(row.get(column) for column, _direction in fields),
    )


def _page_comparison_sql(
    query: GameQuery,
    cursor: GameCursor,
    *,
    before: bool,
) -> tuple[str, dict[str, Any]]:
    """SQL predicate for rows strictly before/after ``cursor`` in sort order.

    SQLite orders NULL first for ASC and last for DESC. The generated branches
    preserve that ordering, so legacy rows without timestamps still paginate.
    """
    fields = sort_fields(query)
    params: dict[str, Any] = {}
    branches: list[str] = []
    equal_terms: list[str] = []

    for index, ((column, direction), value) in enumerate(
        zip(fields, cursor.values, strict=True)
    ):
        param = f"cursor{index}"
        params[param] = value
        descending = direction == "DESC"

        if not before:
            # Rows after the cursor in natural order.
            if descending:
                strict = (
                    f"({column} IS NULL)"
                    if value is None
                    else f"({column} < :{param} OR {column} IS NULL)"
                )
            else:
                strict = (
                    f"({column} IS NOT NULL)"
                    if value is None
                    else f"({column} > :{param})"
                )
        else:
            # Rows before the cursor in natural order (newer when sorted).
            if descending:
                strict = (
                    f"({column} IS NOT NULL)"
                    if value is None
                    else f"({column} > :{param})"
                )
            else:
                strict = (
                    "0"
                    if value is None
                    else f"({column} < :{param} OR {column} IS NULL)"
                )

        branch = " AND ".join([*equal_terms, strict])
        branches.append(f"({branch})")
        equal_terms.append(f"{column} IS :{param}")

    return " OR ".join(branches) if branches else "0", params


@dataclass(frozen=True)
class GameQuery:
    """One immutable description of "which games, in which order, which page"."""

    search: str = ""
    result: str = ""
    analysis_status: str = ""
    ownership: str = ""
    speed: str = ""
    source: str = ""
    batchable_only: bool = False
    favorite_only: bool = False
    tag_names: tuple[str, ...] = ()
    tag_match: str = TAG_MATCH_ALL
    sort: str = DEFAULT_SORT
    usernames: tuple[str, ...] = ()
    limit: int = 25
    offset: int = 0

    def with_offset(self, offset: int) -> GameQuery:
        return replace(self, offset=max(0, int(offset)))


def _escape_like(value: str) -> str:
    """Escape LIKE wildcards so a search for "50%" is literal."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _split_search_tokens(search: str) -> list[str]:
    """Split on whitespace while keeping quoted phrases together."""
    tokens: list[str] = []
    buffer: list[str] = []
    quote: str | None = None
    for char in search:
        if quote is not None:
            if char == quote:
                quote = None
            else:
                buffer.append(char)
            continue
        if char in {'"', "'"}:
            quote = char
            continue
        if char.isspace():
            if buffer:
                tokens.append("".join(buffer))
                buffer = []
            continue
        buffer.append(char)
    if buffer:
        tokens.append("".join(buffer))
    return tokens


def parse_tag_search(
    search: str,
) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Extract ``tag:`` and ``-tag:`` terms from a search string."""
    raw = search or ""
    tokens = _split_search_tokens(raw)
    has_tag_term = any(
        token.lower().startswith(("tag:", "-tag:")) for token in tokens
    )
    if not has_tag_term:
        return raw.strip().lower(), (), ()
    included: list[str] = []
    excluded: list[str] = []
    free: list[str] = []
    for token in tokens:
        lowered = token.lower()
        if lowered.startswith("-tag:"):
            name = " ".join(token[5:].strip().lstrip("#").split())
            if name:
                excluded.append(name)
        elif lowered.startswith("tag:"):
            name = " ".join(token[4:].strip().lstrip("#").split())
            if name:
                included.append(name)
        elif token.strip():
            free.append(token.strip())
    return " ".join(free).strip().lower(), tuple(included), tuple(excluded)


def _dedupe_tag_names(names) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for raw in names:
        name = " ".join(str(raw or "").strip().lstrip("#").split())
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        result.append(name)
    return tuple(result)


def _tag_exists_clause(param: str) -> str:
    return (
        "EXISTS (SELECT 1 FROM game_tags gt JOIN tags t ON t.id = gt.tag_id "
        f"WHERE gt.game_id = games.id AND t.name = :{param} COLLATE NOCASE)"
    )


def build_filters(query: GameQuery) -> tuple[str, dict[str, object]]:
    """Return the ``WHERE`` fragment (with leading space) and its parameters."""
    clauses: list[str] = []
    params: dict[str, object] = {}

    search, search_tags, search_excluded = parse_tag_search(query.search or "")
    if search:
        params["q"] = f"%{_escape_like(search)}%"
        text_columns = " OR ".join(
            f"LOWER({col}) LIKE :q ESCAPE '\\'" for col in SEARCH_COLUMNS
        )
        tag_match = (
            "EXISTS (SELECT 1 FROM game_tags gt JOIN tags t ON t.id = gt.tag_id "
            "WHERE gt.game_id = games.id "
            "AND LOWER(t.name) LIKE :q ESCAPE '\\')"
        )
        clauses.append(f"({text_columns} OR {tag_match})")

    excluded = _dedupe_tag_names(search_excluded)
    for index, tag in enumerate(excluded):
        param = f"tag_excluded{index}"
        params[param] = tag
        clauses.append(f"NOT {_tag_exists_clause(param)}")

    included = _dedupe_tag_names([*query.tag_names, *search_tags])
    if included:
        tag_clauses: list[str] = []
        for index, tag in enumerate(included):
            param = f"tag_included{index}"
            params[param] = tag
            tag_clauses.append(_tag_exists_clause(param))
        if (query.tag_match or "").strip().lower() == TAG_MATCH_ANY:
            clauses.append("(" + " OR ".join(tag_clauses) + ")")
        else:
            clauses.extend(tag_clauses)

    if query.speed:
        clauses.append("LOWER(speed_category) = :speed")
        params["speed"] = query.speed.lower()

    if query.source:
        # Older rows can have a NULL source; they are local files.
        clauses.append("LOWER(COALESCE(source, 'file')) = :source")
        params["source"] = query.source.lower()

    result = (query.result or "").lower()
    if result in _RESULTS:
        if result == RESULT_DRAW:
            clauses.append("result = '1/2-1/2'")
        else:
            usernames = [u.strip().lower() for u in query.usernames if u and u.strip()]
            if not usernames:
                # Win/loss is user-relative; without a known username nothing matches.
                clauses.append("0")
            else:
                for index, username in enumerate(usernames):
                    params[f"user{index}"] = username
                placeholders = ", ".join(f":user{i}" for i in range(len(usernames)))
                win_sql = (
                    f"(result = '1-0' AND LOWER(white) IN ({placeholders})) "
                    f"OR (result = '0-1' AND LOWER(black) IN ({placeholders}))"
                )
                loss_sql = (
                    f"(result = '0-1' AND LOWER(white) IN ({placeholders})) "
                    f"OR (result = '1-0' AND LOWER(black) IN ({placeholders}))"
                )
                clauses.append(f"({win_sql if result == RESULT_WIN else loss_sql})")

    analysis_status = (query.analysis_status or "").strip().lower()
    if analysis_status in ANALYSIS_FILTERS:
        if analysis_status == ANALYSIS_UNANALYZED:
            clauses.append(
                "COALESCE(analysis_status, '') IN ('not_started', 'unanalyzed')"
            )
        elif analysis_status == ANALYSIS_PAUSED:
            clauses.append("analysis_status = 'paused'")
        else:
            # Missing status is legacy data and counts as analyzed; paused is
            # deliberately excluded because it has its own filter.
            clauses.append(
                "COALESCE(analysis_status, '') "
                "NOT IN ('not_started', 'unanalyzed', 'paused')"
            )

    if query.batchable_only:
        clauses.append(
            f"COALESCE(analysis_status, '') IN ({_BATCHABLE_STATUS_SQL})"
        )

    if query.favorite_only:
        clauses.append("COALESCE(is_favorite, 0) = 1")

    ownership = (query.ownership or "").strip().lower()
    if ownership in OWNERSHIP_FILTERS:
        usernames = [u.strip().lower() for u in query.usernames if u and u.strip()]
        if not usernames:
            if ownership == OWNERSHIP_MINE:
                clauses.append("0")
        else:
            for index, username in enumerate(usernames):
                params[f"owner{index}"] = username
            placeholders = ", ".join(f":owner{i}" for i in range(len(usernames)))
            user_sql = (
                f"(LOWER(white) IN ({placeholders}) "
                f"OR LOWER(black) IN ({placeholders}))"
            )
            clauses.append(
                user_sql if ownership == OWNERSHIP_MINE else f"NOT {user_sql}"
            )

    where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
    return where, params


def build_order_by(query: GameQuery) -> str:
    """Whitelisted ORDER BY clause; never interpolates user text."""
    return SORTS.get((query.sort or "").strip().lower(), SORTS[DEFAULT_SORT])
