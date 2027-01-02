# SPDX-License-Identifier: GPL-3.0-only
"""Extract, validate, curate, filter, and grade tactical puzzles from games.

Rules:
- ``eval_before_*`` / ``eval_after_*`` are White-perspective (flipped once in
  ``Analyzer``).
- ``multi_pvs[i]["cp"]`` / ``["mate"]`` are **side-to-move-relative** (positive
  means good for the player to move).
- Multi-PV games enforce uniqueness on a logistic win-chance scale
  (``2 / (1 + exp(-0.00368208 * cp)) - 1``) so ambiguous positions never pass.
- Multi-move lines always have odd length (ending on a user move) and only
  extend past move 1 when the follow-up is **actually forcing** (check, mate,
  promotion, recapture, or material gain on *that* move — never quiet filler).
- Unfiltered sessions use round-robin bucket interleaving across tactical
  themes so players get rich variety (forks, pins, sacrifices, discoveries,
  traps, saves, endgames, and mates) instead of 20 mate-in-1s in a row.
- Every MultiPV puzzle retains its rejected runner-up variation
  (``alt_uci`` / ``alt_san_line`` / ``alt_eval_cp``) so users can see why the
  tempting alternative fails and open it directly in Variation Mode.

Zero Qt dependencies.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any

import chess

from src.backend.analysis.metrics.filters import (
    get_user_color,
    is_analyzed_game,
    parse_summary_json,
)
from src.backend.analysis.tactics.constants import TacticalTheme
from src.backend.analysis.tactics.motifs.detection import detect_candidates

_MATE_SENTINEL_CP = 10_000
_WIN_CHANCE_K = -0.00368208
_MIN_UNIQUE_GAP_CP = 140.0
_MIN_UNIQUE_WC_GAP = 0.25
_MIN_WINNING_CP = 150.0
_CRUSHING_SECOND_CP = 350.0
_CRUSHING_MIN_GAP_CP = 200.0
_CRUSHING_MIN_WC_GAP = 0.20
_ALTERNATIVE_TOLERANCE_CP = 30.0
_LEGACY_SWING_CP = 200.0
_LEGACY_WP_SWING = 0.20
_MAX_SOLUTION_PLIES = 5  # up to 3 user moves
_ENDGAME_MAX_NON_PAWN = 14

_PIECE_VALUES: dict[chess.PieceType, int] = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 0,
}

_SOURCE_FILTERS: frozenset[str] = frozenset({"all", "missed", "opponent", "own"})
_DIFFICULTY_FILTERS: frozenset[str] = frozenset({"all", "easy", "medium", "hard"})
_BAD_CLASSES: frozenset[str] = frozenset({"Blunder", "Mistake", "Miss"})
_BRILLIANT_CLASSES: frozenset[str] = frozenset({"Brilliant", "Great"})
_SACRIFICE_MOTIFS: frozenset[str] = frozenset(
    {TacticalTheme.SACRIFICE.value, TacticalTheme.SMOTHERED_MATE.value}
)
_RICH_MOTIFS: frozenset[str] = frozenset(
    {
        TacticalTheme.FORK.value,
        TacticalTheme.PIN.value,
        TacticalTheme.SKEWER.value,
        TacticalTheme.DISCOVERED_ATTACK.value,
        TacticalTheme.DISCOVERED_CHECK.value,
        TacticalTheme.DOUBLE_CHECK.value,
        TacticalTheme.REMOVAL_OF_DEFENDER.value,
        TacticalTheme.TRAPPED_PIECE.value,
        TacticalTheme.SACRIFICE.value,
        TacticalTheme.PROMOTION.value,
        TacticalTheme.BACK_RANK_MATE.value,
        TacticalTheme.SMOTHERED_MATE.value,
        TacticalTheme.MORPHY_MATE.value,
        TacticalTheme.OPERA_MATE.value,
        TacticalTheme.BODEN_MATE.value,
    }
)
_MATE_THEMES: frozenset[str] = frozenset(
    {"mate_in_1", "mate_in_2", "mate_in_3", "back_rank_mate", "smothered_mate", "morphy_mate", "opera_mate", "boden_mate"}
)
_ENDGAME_THEMES: frozenset[str] = frozenset({"endgame", "pawn_endgame", "rook_endgame"})
_DISCOVERY_THEMES: frozenset[str] = frozenset(
    {"discovered_attack", "discovered_check", "double_check"}
)
_BUCKET_ORDER: tuple[str, ...] = (
    "fork",
    "pin_skewer",
    "sacrifice",
    "discovery",
    "trap_deflection",
    "save",
    "mate",
    "endgame",
    "hanging",
    "tactic",
)


@dataclass(frozen=True)
class PuzzleItem:
    """One validated, curated tactical puzzle extracted from a stored game."""

    game_id: str
    ply: int
    move_number: int
    chess960: bool
    player_color: chess.Color
    fen_start: str
    intro_move_uci: str | None
    fen_before: str
    solution_ucis: tuple[str, ...]
    solution_sans: tuple[str, ...]
    acceptable_first_ucis: tuple[str, ...]
    themes: tuple[str, ...]
    difficulty: str  # "easy" | "medium" | "hard"
    objective: str  # "mate" | "win" | "save"
    mate_in: int | None
    eval_swing_cp: float
    is_missed: bool
    after_opponent_blunder: bool
    is_brilliant: bool
    played_uci: str
    played_san: str
    white: str
    black: str
    date: str
    opening: str
    explanation: str = ""
    timestamp: float = 0.0
    is_own_tactic: bool = False
    alt_uci: str | None = None
    alt_san_line: str = ""
    alt_eval_cp: float | None = None
    alt_eval_mate: int | None = None
    quality_score: float = 0.0

    @property
    def item_key(self) -> str:
        return f"{self.game_id}:{self.ply}"

    @property
    def user_moves_count(self) -> int:
        return (len(self.solution_ucis) + 1) // 2

    @property
    def end_fen(self) -> str:
        """FEN after replaying the full solution line (for Play from here)."""
        board = chess.Board(self.fen_before, chess960=self.chess960)
        for uci in self.solution_ucis:
            try:
                mv = chess.Move.from_uci(uci)
            except ValueError:
                break
            if mv not in board.legal_moves:
                break
            board.push(mv)
        return board.fen()


@dataclass(frozen=True)
class PuzzleCorpusReport:
    """Extracted puzzle pool plus diagnostic counts for honest empty states."""

    items: tuple[PuzzleItem, ...]
    total_games: int
    analyzed_games: int
    unanalyzed_games: int
    has_usernames: bool
    theme_counts: dict[str, int]


def _score_to_cp(cp: Any, mate: Any) -> float | None:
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


def _win_chance(cp: Any, mate: Any) -> float | None:
    """Logistic win-chance curve in ``[-1, +1]`` (side-to-move-relative)."""
    if mate is not None:
        try:
            m = int(mate)
        except (TypeError, ValueError):
            return None
        if m == 0:
            return 0.0
        return 1.0 if m > 0 else -1.0
    if cp is None:
        return None
    try:
        val = float(cp)
    except (TypeError, ValueError):
        return None
    clamped = max(-4000.0, min(4000.0, val))
    return (2.0 / (1.0 + math.exp(_WIN_CHANCE_K * clamped))) - 1.0


def _white_score_to_player_cp(cp: Any, mate: Any, side: chess.Color) -> float | None:
    val = _score_to_cp(cp, mate)
    if val is None:
        return None
    return val if side is chess.WHITE else -val


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    total = 0
    for _sq, piece in board.piece_map().items():
        val = _PIECE_VALUES.get(piece.piece_type, 0)
        total += val if piece.color == color else -val
    return total


def _non_pawn_material(board: chess.Board) -> tuple[int, set[chess.PieceType]]:
    total = 0
    types: set[chess.PieceType] = set()
    for _sq, piece in board.piece_map().items():
        if piece.piece_type in (chess.PAWN, chess.KING):
            continue
        total += _PIECE_VALUES.get(piece.piece_type, 0)
        types.add(piece.piece_type)
    return total, types


def _position_key(fen: str) -> str:
    parts = fen.split()
    return " ".join(parts[:4]) if len(parts) >= 4 else fen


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


def _summary_motifs_by_ply(summary_raw: Any, side_name: str) -> dict[int, list[str]]:
    """Collect confirmed motif names already stored in ``summary_json``."""
    summary = parse_summary_json(summary_raw)
    if not summary:
        return {}
    side_blob = summary.get(side_name)
    if not isinstance(side_blob, dict):
        return {}
    tactics = side_blob.get("tactics")
    if not isinstance(tactics, dict):
        return {}

    motifs: dict[int, list[str]] = {}
    for bucket_name in ("tactical_motifs_details", "missed_tactics_details"):
        entries = tactics.get(bucket_name)
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if bucket_name == "tactical_motifs_details" and entry.get("role") == "allowed":
                continue
            ply = entry.get("ply")
            motif = str(entry.get("motif") or "").strip()
            if isinstance(ply, int) and motif:
                lst = motifs.setdefault(ply, [])
                if motif not in lst:
                    lst.append(motif)
    return motifs


def _format_alt_pv(
    board_before: chess.Board,
    second_entry: dict[str, Any],
) -> tuple[str | None, str, float | None, int | None]:
    pv = second_entry.get("pv")
    if not isinstance(pv, list) or not pv:
        return None, "", None, None
    work = board_before.copy(stack=False)
    sans: list[str] = []
    alt_uci: str | None = None
    for idx, raw_u in enumerate(pv[:4]):
        u = str(raw_u or "").strip()
        if not u:
            break
        try:
            mv = chess.Move.from_uci(u)
        except ValueError:
            break
        if mv not in work.legal_moves:
            break
        if idx == 0:
            alt_uci = u
        sans.append(work.san(mv))
        work.push(mv)
    cp_raw = second_entry.get("cp")
    mate_raw = second_entry.get("mate")
    alt_cp = float(cp_raw) if isinstance(cp_raw, (int, float)) else None
    alt_mate = int(mate_raw) if isinstance(mate_raw, int) else None
    return alt_uci, " ".join(sans), alt_cp, alt_mate


def _passes_multipv_uniqueness(
    move: dict[str, Any],
    *,
    prev_player_cp: float | None,
) -> tuple[bool, float, str, list[str], dict[str, Any] | None]:
    """Validate uniqueness using side-to-move-relative ``multi_pvs`` scores."""
    multi_pvs = move.get("multi_pvs")
    if not isinstance(multi_pvs, list) or len(multi_pvs) < 2:
        return False, 0.0, "", [], None

    first = multi_pvs[0] if isinstance(multi_pvs[0], dict) else {}
    second = multi_pvs[1] if isinstance(multi_pvs[1], dict) else {}
    first_cp = _score_to_cp(first.get("cp"), first.get("mate"))
    second_cp = _score_to_cp(second.get("cp"), second.get("mate"))
    if first_cp is None or second_cp is None:
        return False, 0.0, "", [], None

    first_wc = _win_chance(first.get("cp"), first.get("mate"))
    second_wc = _win_chance(second.get("cp"), second.get("mate"))
    wc_gap = (
        (first_wc - second_wc)
        if first_wc is not None and second_wc is not None
        else 0.0
    )

    first_mate = first.get("mate")
    second_mate = second.get("mate")
    first_mate_int = int(first_mate) if isinstance(first_mate, int) and first_mate > 0 else None
    second_mate_int = (
        int(second_mate) if isinstance(second_mate, int) and second_mate > 0 else None
    )

    gap_cp = first_cp - second_cp

    if first_mate_int is not None and 1 <= first_mate_int <= 5:
        if second_mate_int is not None and (second_mate_int - first_mate_int) < 2:
            return False, 0.0, "", [], None
        objective = "mate"
    elif prev_player_cp is not None and prev_player_cp < -100.0 and first_cp >= -30.0:
        if gap_cp < _MIN_UNIQUE_GAP_CP and wc_gap < _MIN_UNIQUE_WC_GAP:
            return False, 0.0, "", [], None
        objective = "save"
    elif first_cp >= _MIN_WINNING_CP:
        if (
            second_cp >= _CRUSHING_SECOND_CP
            and gap_cp < _CRUSHING_MIN_GAP_CP
            and wc_gap < _CRUSHING_MIN_WC_GAP
        ):
            return False, 0.0, "", [], None
        if gap_cp < _MIN_UNIQUE_GAP_CP and wc_gap < _MIN_UNIQUE_WC_GAP:
            return False, 0.0, "", [], None
        objective = "win"
    else:
        return False, 0.0, "", [], None

    accepted: list[str] = []
    first_pv = first.get("pv")
    if isinstance(first_pv, list) and first_pv:
        accepted.append(str(first_pv[0]))
    if len(multi_pvs) > 1 and (first_cp - second_cp) <= _ALTERNATIVE_TOLERANCE_CP:
        sec_pv = second.get("pv")
        if isinstance(sec_pv, list) and sec_pv:
            alt = str(sec_pv[0])
            if alt and alt not in accepted:
                accepted.append(alt)

    return True, max(0.0, gap_cp), objective, accepted, second


def _passes_legacy_single_pv(
    move: dict[str, Any],
    prev_move: dict[str, Any] | None,
    side: chess.Color,
    *,
    is_missed: bool,
    has_confirmed_motif: bool,
) -> tuple[bool, float, str]:
    """Fallback filter for games analyzed with ``multi_pv=1``."""
    best_white_mate = move.get("best_eval_mate", move.get("eval_before_mate"))
    best_white_cp = move.get("best_eval_cp", move.get("eval_before_cp"))
    best_player_cp = _white_score_to_player_cp(best_white_cp, best_white_mate, side)
    if best_player_cp is None:
        return False, 0.0, ""

    player_mate: int | None = None
    if isinstance(best_white_mate, int) and best_white_mate != 0:
        signed = best_white_mate if side is chess.WHITE else -best_white_mate
        if signed > 0:
            player_mate = signed

    if player_mate is not None and 1 <= player_mate <= 5:
        return True, _MATE_SENTINEL_CP - player_mate * 100.0, "mate"

    prev_cls = str(prev_move.get("classification") or "") if prev_move else ""
    after_player_cp = _white_score_to_player_cp(
        move.get("eval_after_cp"), move.get("eval_after_mate"), side
    )
    swing = (
        max(0.0, best_player_cp - after_player_cp)
        if is_missed and after_player_cp is not None
        else 0.0
    )
    prev_before_cp = (
        _white_score_to_player_cp(
            prev_move.get("eval_before_cp"), prev_move.get("eval_before_mate"), side
        )
        if prev_move is not None
        else None
    )
    if prev_before_cp is not None:
        swing = max(swing, max(0.0, best_player_cp - prev_before_cp))

    if best_player_cp >= _MIN_WINNING_CP and (
        has_confirmed_motif
        or swing >= _LEGACY_SWING_CP
        or (prev_cls in _BAD_CLASSES and swing >= _MIN_UNIQUE_GAP_CP)
    ):
        return True, swing, "win"

    wp_before = move.get("win_chance_before")
    wp_after = move.get("win_chance_after")
    if (
        is_missed
        and isinstance(wp_before, (int, float))
        and isinstance(wp_after, (int, float))
    ):
        wp_drop = (wp_before - wp_after) if side is chess.WHITE else (wp_after - wp_before)
        if wp_drop >= _LEGACY_WP_SWING and best_player_cp >= 100.0:
            return True, max(swing, wp_drop * 1000.0), "win"

    return False, 0.0, ""


def _build_solution_line(
    board_before: chess.Board,
    best_uci: str,
    pv: list[str],
    side: chess.Color,
) -> tuple[tuple[str, ...], tuple[str, ...], int | None]:
    """Build a fair, odd-length tactical line ending on a user move.

    Non-mate lines only extend past move 1 when the *user's follow-up move* is
    genuinely forcing (check, mate, promotion, recapture, or strictly gains
    material relative to the state right before that pair of moves).
    """
    if pv and pv[0] == best_uci:
        raw_seq = [str(u) for u in pv[:_MAX_SOLUTION_PLIES] if u]
    else:
        raw_seq = [best_uci] + [str(u) for u in pv[: _MAX_SOLUTION_PLIES - 1] if u]

    work = board_before.copy(stack=False)
    ucis: list[str] = []
    sans: list[str] = []
    boards: list[chess.Board] = [work.copy(stack=False)]
    moves_obj: list[chess.Move] = []
    mate_ply: int | None = None

    for idx, uci in enumerate(raw_seq):
        try:
            mv = chess.Move.from_uci(uci)
        except ValueError:
            break
        if mv not in work.legal_moves:
            break
        san = work.san(mv)
        work.push(mv)
        ucis.append(uci)
        sans.append(san)
        moves_obj.append(mv)
        boards.append(work.copy(stack=False))
        if work.is_checkmate():
            mate_ply = idx + 1
            break

    if not ucis:
        return (), (), None

    if mate_ply is not None and (mate_ply % 2 == 1):
        mate_in = (mate_ply + 1) // 2
        return tuple(ucis[:mate_ply]), tuple(sans[:mate_ply]), mate_in

    if len(ucis) % 2 == 0:
        ucis.pop()
        sans.pop()
        moves_obj.pop()

    keep_len = 1
    while keep_len + 2 <= len(ucis):
        opp_idx = keep_len
        next_user_idx = keep_len + 1
        b_before_opp = boards[opp_idx]
        b_before_user = boards[next_user_idx]
        b_after_user = boards[next_user_idx + 1]
        mv_opp = moves_obj[opp_idx]
        mv_u = moves_obj[next_user_idx]

        is_check_or_promo = (
            b_after_user.is_check()
            or b_after_user.is_checkmate()
            or mv_u.promotion is not None
        )
        is_capture = b_before_user.is_capture(mv_u)
        is_recapture = is_capture and mv_u.to_square == mv_opp.to_square
        # Net material gained by this specific move pair (NOT cumulative since ply 0).
        gained_this_pair = (
            _material_balance(b_after_user, side)
            > _material_balance(b_before_opp, side)
        )
        won_piece_now = (
            _material_balance(b_after_user, side)
            > _material_balance(b_before_user, side)
            and is_capture
        )
        if is_check_or_promo or is_recapture or (is_capture and (gained_this_pair or won_piece_now)):
            keep_len += 2
        else:
            break

    return tuple(ucis[:keep_len]), tuple(sans[:keep_len]), None


def _derive_themes(
    board_before: chess.Board,
    solution_ucis: tuple[str, ...],
    side: chess.Color,
    *,
    classification: str,
    objective: str,
    stored_motifs: list[str],
    mate_in: int | None,
) -> tuple[str, ...]:
    """Detect motifs across the full solution line plus endgame/defensive tags."""
    themes: list[str] = []

    def _add(tag: str) -> None:
        if tag and tag not in themes:
            themes.append(tag)

    if mate_in is not None:
        _add(f"mate_in_{min(3, mate_in)}")

    for motif in stored_motifs:
        _add(motif)

    # Scan every user move in the solution line so multi-move combos get real tags.
    work = board_before.copy(stack=False)
    for ply_idx, uci in enumerate(solution_ucis):
        try:
            mv = chess.Move.from_uci(uci)
        except ValueError:
            break
        if mv not in work.legal_moves:
            break
        after = work.copy(stack=False)
        after.push(mv)
        if ply_idx % 2 == 0:
            try:
                facts = detect_candidates(
                    work,
                    after,
                    mv,
                    side,
                    classification=classification if ply_idx == 0 else None,
                )
                for fact in facts:
                    _add(fact.motif)
            except Exception:  # noqa: BLE001 - enrichment must never drop a puzzle
                pass
        work = after

    if objective == "save":
        _add("defensive_move")

    non_pawn, piece_types = _non_pawn_material(board_before)
    if non_pawn <= _ENDGAME_MAX_NON_PAWN:
        if not piece_types:
            _add("pawn_endgame")
        elif piece_types == {chess.ROOK}:
            _add("rook_endgame")
        else:
            _add("endgame")

    return tuple(themes)


def _classify_difficulty(solution_len: int, themes: tuple[str, ...]) -> str:
    if (
        solution_len >= 5
        or any(t in _SACRIFICE_MOTIFS for t in themes)
        or "mate_in_3" in themes
    ):
        return "hard"
    if solution_len >= 3:
        return "medium"
    return "easy"


def _primary_bucket(item: PuzzleItem) -> str:
    """Assign one primary diversity bucket for balanced round-robin curation."""
    tset = set(item.themes)
    if "fork" in tset:
        return "fork"
    if "pin" in tset or "skewer" in tset:
        return "pin_skewer"
    if tset & _SACRIFICE_MOTIFS:
        return "sacrifice"
    if tset & _DISCOVERY_THEMES:
        return "discovery"
    if "trapped_piece" in tset or "removal_of_defender" in tset or "promotion" in tset:
        return "trap_deflection"
    if item.objective == "save" or "defensive_move" in tset:
        return "save"
    if item.mate_in is not None or (tset & _MATE_THEMES):
        return "mate"
    if tset & _ENDGAME_THEMES:
        return "endgame"
    if "hanging_piece" in tset:
        return "hanging"
    return "tactic"


def _puzzle_quality_score(
    *,
    themes: tuple[str, ...],
    solution_len: int,
    eval_swing_cp: float,
    is_missed: bool,
    is_brilliant: bool,
    objective: str,
) -> float:
    """Rank puzzles by tactical richness, clarity, and personal learning value."""
    tset = set(themes)
    score = min(eval_swing_cp, 1500.0) / 100.0  # cap swing so mates don't dominate
    score += len(tset & _RICH_MOTIFS) * 8.0
    if tset & _SACRIFICE_MOTIFS:
        score += 6.0
    if solution_len == 3:
        score += 5.0
    elif solution_len >= 5:
        score += 6.0
    if is_missed:
        score += 4.5
    if is_brilliant:
        score += 3.5
    if objective == "save":
        score += 3.0
    if tset & _ENDGAME_THEMES:
        score += 2.0
    return score


def _curate_diverse_order(items: list[PuzzleItem]) -> list[PuzzleItem]:
    """Round-robin interleave theme buckets and space mates apart (~max 1 in 5)."""
    buckets: dict[str, list[PuzzleItem]] = {name: [] for name in _BUCKET_ORDER}
    for item in items:
        buckets[_primary_bucket(item)].append(item)

    for bucket_items in buckets.values():
        bucket_items.sort(
            key=lambda p: (p.quality_score, p.timestamp),
            reverse=True,
        )

    def _is_mate_puzzle(p: PuzzleItem) -> bool:
        return p.mate_in is not None or p.objective == "mate"

    def _next_non_mate(name: str) -> PuzzleItem | None:
        lst = buckets[name]
        for idx, cand in enumerate(lst):
            if not _is_mate_puzzle(cand):
                return lst.pop(idx)
        return None

    curated: list[PuzzleItem] = []
    deferred_mates: list[PuzzleItem] = []
    slots_since_mate = 5  # allow 1 early mate, then enforce spacing

    while True:
        added_any = False
        for name in _BUCKET_ORDER:
            lst = buckets[name]
            if not lst:
                continue
            if _is_mate_puzzle(lst[0]) and slots_since_mate < 4:
                alt = _next_non_mate(name)
                if alt is not None:
                    curated.append(alt)
                    slots_since_mate += 1
                    added_any = True
                else:
                    deferred_mates.append(lst.pop(0))
                    added_any = True
                continue
            picked = lst.pop(0)
            curated.append(picked)
            slots_since_mate = 0 if _is_mate_puzzle(picked) else slots_since_mate + 1
            added_any = True
        if not added_any:
            break

    # Interleave remaining mate puzzles at the tail spaced cleanly if non-mates exist.
    if deferred_mates:
        deferred_mates.sort(key=lambda p: (p.quality_score, p.timestamp), reverse=True)
        curated.extend(deferred_mates)
    return curated


def extract_puzzles_from_games(
    games: list[dict[str, Any]],
    *,
    usernames: list[str] | set[str],
    include_engine_games: bool = False,
    game_id: str | None = None,
) -> PuzzleCorpusReport:
    """Extract validated, deduplicated, richly tagged puzzles from stored games."""
    usernames_lower = {u.strip().lower() for u in usernames if str(u).strip()}
    has_usernames = bool(usernames_lower)

    total_games = 0
    analyzed_games = 0
    unanalyzed_games = 0
    theme_counts: dict[str, int] = {}
    seen_positions: set[str] = set()
    seen_lines: set[tuple[str, ...]] = set()
    items: list[PuzzleItem] = []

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
        if matched is None:
            continue
        user_color = chess.WHITE if matched == "white" else chess.BLACK

        chess960 = bool(g.get("chess960", 0))
        moves = _parse_moves(g.get("moves_json"))
        if not moves:
            continue

        stored_motifs = _summary_motifs_by_ply(g.get("summary_json"), matched)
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
            fen_before = str(move.get("fen_before") or "").strip()
            best_uci = str(move.get("best_move") or "").strip()
            played_uci = str(move.get("uci") or "").strip()
            if not fen_before or not best_uci or not played_uci:
                continue

            parts = fen_before.split()
            if len(parts) < 2:
                continue
            side = chess.WHITE if parts[1] == "w" else chess.BLACK
            if side != user_color:
                continue

            ply_int = int(move.get("ply", idx))
            cls = str(move.get("classification") or "")
            is_missed = cls in _BAD_CLASSES and best_uci != played_uci
            is_brilliant = cls in _BRILLIANT_CLASSES
            prev_move = moves[idx - 1] if idx > 0 else None
            prev_cls = str(prev_move.get("classification") or "") if prev_move else ""
            after_opp_blunder = prev_cls in _BAD_CLASSES
            ply_motifs = stored_motifs.get(ply_int, [])
            has_rich_stored_motif = any(m in _RICH_MOTIFS for m in ply_motifs)
            is_own_tactic = (is_brilliant or has_rich_stored_motif) and not is_missed

            if not (is_missed or after_opp_blunder or is_own_tactic):
                continue

            pos_key = _position_key(fen_before)
            if pos_key in seen_positions:
                continue

            prev_player_cp = (
                _white_score_to_player_cp(
                    prev_move.get("eval_before_cp"),
                    prev_move.get("eval_before_mate"),
                    side,
                )
                if prev_move is not None
                else None
            )
            has_multi_pv = (
                isinstance(move.get("multi_pvs"), list) and len(move["multi_pvs"]) >= 2
            )
            second_entry: dict[str, Any] | None = None
            if has_multi_pv:
                ok, swing_cp, objective, accepted_alt, second_entry = (
                    _passes_multipv_uniqueness(
                        move, prev_player_cp=prev_player_cp
                    )
                )
            else:
                ok, swing_cp, objective = _passes_legacy_single_pv(
                    move,
                    prev_move,
                    side,
                    is_missed=is_missed,
                    has_confirmed_motif=bool(ply_motifs),
                )
                accepted_alt = [best_uci]

            if not ok:
                continue

            try:
                board_before = chess.Board(fen_before, chess960=chess960)
                first_move = chess.Move.from_uci(best_uci)
                played_move = chess.Move.from_uci(played_uci)
            except ValueError:
                continue
            if board_before.legal_moves.count() <= 1:
                continue
            if first_move not in board_before.legal_moves:
                continue

            pv_raw = move.get("pv")
            pv_list = [str(u) for u in pv_raw if u] if isinstance(pv_raw, list) else []
            solution_ucis, solution_sans, mate_in = _build_solution_line(
                board_before, best_uci, pv_list, side
            )
            if not solution_ucis:
                continue

            # Deduplicate identical tactical lines (e.g. Rxh6+ Kg8 Nf6+ gxf6 Rg6+).
            if len(solution_ucis) >= 3 and solution_ucis in seen_lines:
                continue

            if objective == "mate" and mate_in is None:
                objective = "win"

            acceptable_first: list[str] = [solution_ucis[0]]
            for cand_uci in accepted_alt:
                if cand_uci in acceptable_first:
                    continue
                try:
                    cm = chess.Move.from_uci(cand_uci)
                except ValueError:
                    continue
                if cm in board_before.legal_moves:
                    acceptable_first.append(cand_uci)

            intro_uci: str | None = None
            fen_start = fen_before
            if prev_move is not None:
                raw_prev_uci = str(prev_move.get("uci") or "").strip()
                raw_prev_fen = str(prev_move.get("fen_before") or "").strip()
                if raw_prev_uci and raw_prev_fen:
                    try:
                        prev_board = chess.Board(raw_prev_fen, chess960=chess960)
                        pm = chess.Move.from_uci(raw_prev_uci)
                        if pm in prev_board.legal_moves:
                            intro_uci = raw_prev_uci
                            fen_start = raw_prev_fen
                    except ValueError:
                        pass

            themes = _derive_themes(
                board_before,
                solution_ucis,
                side,
                classification=cls,
                objective=objective,
                stored_motifs=ply_motifs,
                mate_in=mate_in,
            )
            difficulty = _classify_difficulty(len(solution_ucis), themes)
            played_san = (
                str(move.get("san") or board_before.san(played_move))
                if played_move in board_before.legal_moves
                else str(move.get("san") or "")
            )

            alt_uci: str | None = None
            alt_san_line = ""
            alt_eval_cp: float | None = None
            alt_eval_mate: int | None = None
            if second_entry is not None:
                alt_uci, alt_san_line, alt_eval_cp, alt_eval_mate = _format_alt_pv(
                    board_before, second_entry
                )

            quality_score = _puzzle_quality_score(
                themes=themes,
                solution_len=len(solution_ucis),
                eval_swing_cp=swing_cp,
                is_missed=is_missed,
                is_brilliant=is_brilliant,
                objective=objective,
            )

            seen_positions.add(pos_key)
            if len(solution_ucis) >= 3:
                seen_lines.add(solution_ucis)
            for t in themes:
                theme_counts[t] = theme_counts.get(t, 0) + 1

            items.append(
                PuzzleItem(
                    game_id=gid,
                    ply=ply_int,
                    move_number=int(move.get("move_number", (idx // 2) + 1)),
                    chess960=chess960,
                    player_color=side,
                    fen_start=fen_start,
                    intro_move_uci=intro_uci,
                    fen_before=fen_before,
                    solution_ucis=solution_ucis,
                    solution_sans=solution_sans,
                    acceptable_first_ucis=tuple(acceptable_first),
                    themes=themes,
                    difficulty=difficulty,
                    objective=objective,
                    mate_in=mate_in,
                    eval_swing_cp=swing_cp,
                    is_missed=is_missed,
                    after_opponent_blunder=after_opp_blunder,
                    is_brilliant=is_brilliant,
                    played_uci=played_uci,
                    played_san=played_san,
                    white=white,
                    black=black,
                    date=date,
                    opening=opening,
                    explanation=str(move.get("explanation") or ""),
                    timestamp=ts,
                    is_own_tactic=is_own_tactic,
                    alt_uci=alt_uci,
                    alt_san_line=alt_san_line,
                    alt_eval_cp=alt_eval_cp,
                    alt_eval_mate=alt_eval_mate,
                    quality_score=quality_score,
                )
            )

    curated = _curate_diverse_order(items)
    return PuzzleCorpusReport(
        items=tuple(curated),
        total_games=total_games,
        analyzed_games=analyzed_games,
        unanalyzed_games=unanalyzed_games,
        has_usernames=has_usernames,
        theme_counts=theme_counts,
    )


def filter_and_sort_puzzles(
    items: tuple[PuzzleItem, ...] | list[PuzzleItem],
    *,
    source: str = "all",
    difficulty: str = "all",
    theme: str = "all",
    exclude_keys: set[str] | frozenset[str] = frozenset(),
) -> tuple[list[PuzzleItem], dict[str, int]]:
    """Fast O(N) filtering with theme-balanced round-robin ordering."""
    src = source if source in _SOURCE_FILTERS else "all"
    diff = difficulty if difficulty in _DIFFICULTY_FILTERS else "all"
    theme_filter = theme or "all"

    theme_counts: dict[str, int] = {}
    filtered: list[PuzzleItem] = []

    for item in items:
        if exclude_keys and item.item_key in exclude_keys:
            continue
        if src == "missed" and not item.is_missed:
            continue
        if src == "opponent" and not item.after_opponent_blunder:
            continue
        if src == "own" and not item.is_own_tactic:
            continue
        if diff != "all" and item.difficulty != diff:
            continue
        for t in item.themes:
            theme_counts[t] = theme_counts.get(t, 0) + 1
        if theme_filter != "all" and theme_filter not in item.themes:
            continue
        filtered.append(item)

    if theme_filter == "all":
        return _curate_diverse_order(filtered), theme_counts

    filtered.sort(
        key=lambda p: (p.quality_score, p.timestamp),
        reverse=True,
    )
    return filtered, theme_counts


def grade_puzzle_move(
    item: PuzzleItem,
    board_before_move: chess.Board,
    move: chess.Move,
    step: int,
) -> tuple[str, str | None]:
    """Evaluate a user move at even ply ``step`` in ``item.solution_ucis``."""
    if step < 0 or step >= len(item.solution_ucis):
        return "incorrect", None

    uci = move.uci()
    expected_uci = item.solution_ucis[step]

    is_last_step = step == len(item.solution_ucis) - 1
    if is_last_step and item.mate_in is not None:
        probe = board_before_move.copy(stack=False)
        if move in probe.legal_moves:
            probe.push(move)
            if probe.is_checkmate():
                return "solved", None

    accepted = item.acceptable_first_ucis if step == 0 else (expected_uci,)
    if uci in accepted:
        if is_last_step:
            return "solved", None
        reply_uci = (
            item.solution_ucis[step + 1]
            if step + 1 < len(item.solution_ucis)
            else None
        )
        return "continue", reply_uci

    if step == 0 and item.is_missed and uci == item.played_uci:
        return "repeated", None
    return "incorrect", None
