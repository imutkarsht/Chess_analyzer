"""Normalized identity keys for imported and stored games."""

from __future__ import annotations

import datetime
import hashlib
import re

_HEADER_LINE_RE = re.compile(
    r'^\[([A-Za-z0-9_]+)\s+"((?:\\.|[^"\\])*)"\]\s*$', re.MULTILINE
)
_BRACE_COMMENT_RE = re.compile(r"\{[^}]*\}")
_VARIATION_RE = re.compile(r"\([^()]*\)")
_LINE_COMMENT_RE = re.compile(r";[^\n]*")
_NAG_RE = re.compile(r"\$\d+")
_MOVE_NUMBER_RE = re.compile(r"\b\d+\.(?:\.\.)?")
_RESULT_TOKENS = frozenset({"1-0", "0-1", "1/2-1/2", "*"})
_CASTLING_ZERO_RE = re.compile(r"^0(-0){1,2}([+#!?]*)$")
_TRAILING_ANNOTATION_RE = re.compile(r"[+#!?]+$")
_END_TIME_RE = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})")
_DATE_RE = re.compile(r"(\d{4})[.\-/](\d{2})[.\-/](\d{2})")


def normalize_date(value: str | None) -> str:
    """PGN dates use 2024.05.06; API dates use 2024-05-06."""
    return (value or "").strip().replace("-", ".").replace("/", ".")


def game_identity_key(
    date: str | None,
    white: str | None,
    black: str | None,
    result: str | None,
) -> tuple[str, str, str, str]:
    """Return the cheap natural key used for 'already in history' badges."""
    return (
        normalize_date(date),
        (white or "").strip().casefold(),
        (black or "").strip().casefold(),
        (result or "").strip(),
    )


def _pgn_headers(pgn: str | None) -> dict[str, str]:
    headers: dict[str, str] = {}
    for match in _HEADER_LINE_RE.finditer(pgn or ""):
        headers.setdefault(match.group(1).casefold(), match.group(2).strip())
    return headers


def _strip_nested_variations(text: str) -> str:
    while True:
        updated = _VARIATION_RE.sub(" ", text)
        if updated == text:
            return text
        text = updated


def normalize_pgn_movetext(pgn: str | None) -> str:
    """Return move tokens only, ignoring headers, clocks, comments, and layout.

    The same Chess.com game can arrive with full API headers or a minimal
    imported PGN whose date/clock annotations differ. The mainline moves are
    the stable identity, so normalize them before comparing.
    """
    text = _HEADER_LINE_RE.sub(" ", pgn or "")
    text = _BRACE_COMMENT_RE.sub(" ", text)
    text = _LINE_COMMENT_RE.sub(" ", text)
    text = _strip_nested_variations(text)
    text = _NAG_RE.sub(" ", text)
    text = _MOVE_NUMBER_RE.sub(" ", text)
    tokens: list[str] = []
    for raw in text.split():
        token = raw.strip()
        if not token or token in _RESULT_TOKENS:
            continue
        if _CASTLING_ZERO_RE.match(token):
            token = token.replace("0", "O")
        token = _TRAILING_ANNOTATION_RE.sub("", token)
        if token and any(ch.isalnum() for ch in token):
            tokens.append(token)
    return " ".join(tokens)


def game_content_identity(
    white: str | None,
    black: str | None,
    result: str | None,
    pgn: str | None,
) -> tuple[str, str, str, str, str]:
    """Return a header-insensitive content identity for one game."""
    headers = _pgn_headers(pgn)
    moves = normalize_pgn_movetext(pgn)
    if not moves:
        moves = " ".join((pgn or "").split())
    return (
        " ".join((white or "").strip().casefold().split()),
        " ".join((black or "").strip().casefold().split()),
        str(result or "").strip(),
        " ".join((headers.get("fen") or "").split()),
        hashlib.sha256(moves.encode("utf-8")).hexdigest(),
    )


def game_end_time(pgn: str | None) -> str:
    """Return normalized clock time from the EndTime header, or empty."""
    raw = _pgn_headers(pgn).get("endtime") or ""
    match = _END_TIME_RE.search(raw)
    if not match:
        return ""
    return f"{int(match.group(1)):02d}:{match.group(2)}:{match.group(3)}"


def game_date_value(
    pgn: str | None, fallback_date: str | None = None
) -> datetime.date | None:
    """Return the PGN/list date as a date object, preferring UTC headers."""
    headers = _pgn_headers(pgn)
    candidates = [headers.get("utcdate"), headers.get("date"), fallback_date]
    for candidate in candidates:
        match = _DATE_RE.search(str(candidate or ""))
        if not match:
            continue
        try:
            return datetime.date(
                int(match.group(1)), int(match.group(2)), int(match.group(3))
            )
        except ValueError:
            continue
    return None


def same_game_content(
    identity_a: tuple[str, str, str, str, str],
    end_time_a: str,
    date_a: datetime.date | None,
    identity_b: tuple[str, str, str, str, str],
    end_time_b: str,
    date_b: datetime.date | None,
) -> bool:
    """Decide whether two content-identical rows are the same occurrence."""
    if identity_a != identity_b:
        return False
    if end_time_a and end_time_b:
        return end_time_a == end_time_b
    if date_a is not None and date_b is not None:
        # Adjacent calendar days are the timezone-shift signature of the
        # same game; identical dates without a clock can be distinct rematches.
        return abs((date_a - date_b).days) == 1
    return False
