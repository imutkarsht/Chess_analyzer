# SPDX-License-Identifier: GPL-3.0-only
"""Extract, filter, sort, and grade Retry-Your-Mistakes drill items."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

import chess

from src.backend.analysis.metrics.filters import get_user_color, is_analyzed_game

_SEVERITY_GROUPS: dict[str, frozenset[str]] = {
    "blunders": frozenset({"Blunder", "Miss"}),
    "blunders_mistakes": frozenset({"Blunder", "Mistake", "Miss"}),
    "all": frozenset({"Blunder", "Mistake", "Miss", "Inaccuracy"}),
}
_ACCEPTABLE_CP_TOLERANCE = 30
_MATE_SENTINEL_CP = 10_000


@dataclass(frozen=True)
class MistakeItem:
    """One drillable mistake pulled from an analyzed game."""

    game_id: str
    ply: int
    move_number: int
    chess960: bool
    player_color: chess.Color
    fen_before: str
    prev_move_uci: str | None
    played_uci: str
    played_san: str
    best_uci: str
    best_san: str
    acceptable_ucis: tuple[str, ...]
    classification: str
    eval_loss_cp: float
    white: str
    black: str
    date: str
    opening: str
    explanation: str = ""
    pv: tuple[str, ...] = ()
    timestamp: float = 0.0
    is_user_mistake: bool = True

    @property
    def item_key(self) -> str:
        return f"{self.game_id}:{self.ply}"


@dataclass(frozen=True)
class MistakeCorpusReport:
    """Filtered mistake items plus diagnostic counts for rich empty states."""

    items: tuple[MistakeItem, ...]
    total_games: int
    analyzed_games: int
    unanalyzed_games: int
    has_usernames: bool
    available_by_severity: dict[str, int]


def _score_to_white_cp(cp: Any, mate: Any) -> float | None:
    if mate is not None:
        try:
            m = int(mate)
        except (TypeError, ValueError):
            return None
        if m == 0:
            return 0.0
        return float(_MATE_SENTINEL_CP - min(abs(m), 99) * 10) * (1.0 if m > 0 else -1.0)
    if cp is not None:
        try:
            return float(cp)
        except (TypeError, ValueError):
            return None
    return None


def _compute_eval_loss_cp(move: dict[str, Any], player_color: chess.Color) -> float:
    before = _score_to_white_cp(move.get("eval_before_cp"), move.get("eval_before_mate"))
    after = _score_to_white_cp(move.get("eval_after_cp"), move.get("eval_after_mate"))
    if before is None or after is None:
        return 0.0
    sign = 1.0 if player_color is chess.WHITE else -1.0
    return max(0.0, (before - after) * sign)


def _extract_acceptable_ucis(
    board: chess.Board,
    move: dict[str, Any],
    best_uci: str,
    player_color: chess.Color,
) -> tuple[str, ...]:
    accepted: list[str] = [best_uci]
    best_white_cp = _score_to_white_cp(
        move.get("best_eval_cp", move.get("eval_before_cp")),
        move.get("best_eval_mate", move.get("eval_before_mate")),
    )
    multi_pvs = move.get("multi_pvs")
    if best_white_cp is None or not isinstance(multi_pvs, list):
        return tuple(accepted)

    sign = 1.0 if player_color is chess.WHITE else -1.0
    best_player_cp = best_white_cp * sign
    for entry in multi_pvs:
        if not isinstance(entry, dict):
            continue
        pv = entry.get("pv")
        if not isinstance(pv, list) or not pv:
            continue
        candidate_uci = str(pv[0] or "").strip()
        if not candidate_uci or candidate_uci in accepted:
            continue
        cand_white_cp = _score_to_white_cp(entry.get("cp"), entry.get("mate"))
        if cand_white_cp is None:
            continue
        if (best_player_cp - (cand_white_cp * sign)) > _ACCEPTABLE_CP_TOLERANCE:
            continue
        try:
            cand_move = chess.Move.from_uci(candidate_uci)
        except ValueError:
            continue
        if cand_move in board.legal_moves:
            accepted.append(candidate_uci)
    return tuple(accepted)


def _parse_moves(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [m for m in raw if isinstance(m, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            return []
        if isinstance(parsed, list):
            return [m for m in parsed if isinstance(m, dict)]
    return []


def extract_mistakes_from_games(
    games: list[dict[str, Any]],
    *,
    usernames: list[str] | set[str],
    severity: str = "blunders_mistakes",
    order: str = "worst",
    include_engine_games: bool = False,
    include_both_sides: bool = False,
    game_id: str | None = None,
) -> MistakeCorpusReport:
    """Extract drillable mistakes from stored game dicts without re-running Stockfish."""
    allowed_classes = _SEVERITY_GROUPS.get(severity, _SEVERITY_GROUPS["blunders_mistakes"])
    usernames_lower = {u.strip().lower() for u in usernames if str(u).strip()}
    has_usernames = bool(usernames_lower)

    total_games = 0
    analyzed_games = 0
    unanalyzed_games = 0
    available: dict[str, int] = {
        "Blunder": 0,
        "Mistake": 0,
        "Miss": 0,
        "Inaccuracy": 0,
    }
    items: list[MistakeItem] = []

    for g in games:
        gid = str(g.get("id") or "")
        if not gid:
            continue
        if game_id is not None and gid != game_id:
            continue

        is_engine_game = str(g.get("source") or "").strip().lower() == "chessanalyzer"
        if is_engine_game and game_id is None and not include_engine_games:
            continue

        total_games += 1
        if not is_analyzed_game(g):
            unanalyzed_games += 1
            continue
        analyzed_games += 1

        eff_users = usernames_lower | {"you"} if is_engine_game else usernames_lower
        matched = get_user_color(g, eff_users)
        matched_color = (
            chess.WHITE
            if matched == "white"
            else (chess.BLACK if matched == "black" else None)
        )
        if include_both_sides or game_id is not None:
            target_color: chess.Color | None = None
        else:
            if matched_color is None:
                continue
            target_color = matched_color

        chess960 = bool(g.get("chess960", 0))
        moves = _parse_moves(g.get("moves_json"))
        white = str(g.get("white") or "White")
        black = str(g.get("black") or "Black")
        date = str(g.get("date") or "")
        opening = str(g.get("opening") or "")
        try:
            ts = float(g.get("timestamp") or 0.0)
        except (TypeError, ValueError):
            ts = 0.0

        for idx, move in enumerate(moves):
            if move.get("is_book_move"):
                continue
            cls = str(move.get("classification") or "")
            if cls not in available:
                continue
            fen_before = str(move.get("fen_before") or "").strip()
            best_uci = str(move.get("best_move") or "").strip()
            played_uci = str(move.get("uci") or "").strip()
            if not fen_before or not best_uci or not played_uci or best_uci == played_uci:
                continue
            try:
                board = chess.Board(fen_before, chess960=chess960)
                best_move = chess.Move.from_uci(best_uci)
                played_move = chess.Move.from_uci(played_uci)
            except ValueError:
                continue
            if best_move not in board.legal_moves or played_move not in board.legal_moves:
                continue

            side = board.turn
            if target_color is not None and side != target_color:
                continue

            available[cls] += 1
            if cls not in allowed_classes:
                continue

            prev_uci: str | None = None
            if idx > 0:
                raw_prev = str(moves[idx - 1].get("uci") or "").strip()
                if raw_prev:
                    prev_uci = raw_prev

            pv_raw = move.get("pv")
            pv_tuple = (
                tuple(str(p) for p in pv_raw[:8] if p)
                if isinstance(pv_raw, list)
                else ()
            )
            acceptable = _extract_acceptable_ucis(board, move, best_uci, side)
            items.append(
                MistakeItem(
                    game_id=gid,
                    ply=int(move.get("ply", idx)),
                    move_number=int(move.get("move_number", (idx // 2) + 1)),
                    chess960=chess960,
                    player_color=side,
                    fen_before=fen_before,
                    prev_move_uci=prev_uci,
                    played_uci=played_uci,
                    played_san=str(move.get("san") or board.san(played_move)),
                    best_uci=best_uci,
                    best_san=board.san(best_move),
                    acceptable_ucis=acceptable,
                    classification=cls,
                    eval_loss_cp=_compute_eval_loss_cp(move, side),
                    white=white,
                    black=black,
                    date=date,
                    opening=opening,
                    explanation=str(move.get("explanation") or ""),
                    pv=pv_tuple,
                    timestamp=ts,
                    is_user_mistake=(
                        matched_color is not None and side == matched_color
                    ),
                )
            )

    if order == "recent":
        items.sort(key=lambda m: (m.timestamp, m.eval_loss_cp), reverse=True)
    elif order == "oldest":
        items.sort(key=lambda m: (m.timestamp, -m.eval_loss_cp))
    else:
        items.sort(key=lambda m: (m.eval_loss_cp, m.timestamp), reverse=True)

    return MistakeCorpusReport(
        items=tuple(items),
        total_games=total_games,
        analyzed_games=analyzed_games,
        unanalyzed_games=unanalyzed_games,
        has_usernames=has_usernames,
        available_by_severity=available,
    )


def filter_and_sort_mistakes(
    items: tuple[MistakeItem, ...] | list[MistakeItem],
    *,
    severity: str = "blunders_mistakes",
    order: str = "worst",
    include_both_sides: bool = False,
    exclude_keys: set[str] | frozenset[str] = frozenset(),
) -> tuple[list[MistakeItem], dict[str, int]]:
    """Fast O(N) in-memory filter & sort over a cached mistake corpus."""
    allowed_classes = _SEVERITY_GROUPS.get(severity, _SEVERITY_GROUPS["blunders_mistakes"])
    available: dict[str, int] = {
        "Blunder": 0,
        "Mistake": 0,
        "Miss": 0,
        "Inaccuracy": 0,
    }
    filtered: list[MistakeItem] = []
    for item in items:
        if not include_both_sides and not item.is_user_mistake:
            continue
        if exclude_keys and item.item_key in exclude_keys:
            continue
        if item.classification in available:
            available[item.classification] += 1
        if item.classification in allowed_classes:
            filtered.append(item)

    if order == "recent":
        filtered.sort(key=lambda m: (m.timestamp, m.eval_loss_cp), reverse=True)
    elif order == "oldest":
        filtered.sort(key=lambda m: (m.timestamp, -m.eval_loss_cp))
    else:
        filtered.sort(key=lambda m: (m.eval_loss_cp, m.timestamp), reverse=True)
    return filtered, available


def grade_mistake_attempt(item: MistakeItem, move: chess.Move) -> str:
    """Return ``'solved'``, ``'repeated'``, or ``'incorrect'`` for a user move."""
    uci = move.uci()
    if uci in item.acceptable_ucis:
        return "solved"
    if uci == item.played_uci:
        return "repeated"
    return "incorrect"


def game_has_user_mistakes(game: Any, usernames: list[str] | set[str]) -> bool:
    """Fast check for whether a loaded ``GameAnalysis`` has any user mistake."""
    if game is None or getattr(game, "status", "not_started") != "completed":
        return False
    meta = getattr(game, "metadata", None)
    if meta is None:
        return False
    white = str(getattr(meta, "white", "") or "")
    black = str(getattr(meta, "black", "") or "")
    source = str(getattr(meta, "source", "") or "").strip().lower()
    is_engine = source == "chessanalyzer"
    users = {str(u).strip().lower() for u in usernames if str(u).strip()}
    if is_engine:
        users.add("you")
    matched = get_user_color({"white": white, "black": black}, users)
    if matched is None:
        return False
    want_white = matched == "white"
    drillable = _SEVERITY_GROUPS["all"]
    for idx, move in enumerate(getattr(game, "moves", ()) or ()):
        if getattr(move, "is_book_move", False):
            continue
        if str(getattr(move, "classification", "") or "") not in drillable:
            continue
        fen_before = str(getattr(move, "fen_before", "") or "").strip()
        if fen_before:
            parts = fen_before.split()
            if len(parts) >= 2:
                is_white_move = parts[1] == "w"
            else:
                is_white_move = (idx % 2) == 0
        else:
            is_white_move = (idx % 2) == 0
        if is_white_move == want_white:
            return True
    return False
