# SPDX-License-Identifier: GPL-3.0-only
"""Domain models for the unified Play & Learn session engine."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import chess


class PlayMode(StrEnum):
    ENGINE_MATCH = "engine_match"
    RETRY_MISTAKES = "retry_mistakes"
    PUZZLE = "puzzle"


class PositionSource(StrEnum):
    INITIAL = "initial"
    CUSTOM = "custom"
    ANALYSIS = "analysis"
    EXPLORER = "explorer"
    PGN = "pgn"


@dataclass(frozen=True)
class ClockConfig:
    """Time-control settings for a live match (``None`` initial = untimed)."""

    initial_seconds: int | None = None
    increment_seconds: int = 0

    @property
    def enabled(self) -> bool:
        return self.initial_seconds is not None and self.initial_seconds > 0

    def pgn_header(self) -> str:
        if not self.enabled or self.initial_seconds is None:
            return "-"
        return f"{self.initial_seconds}+{max(0, self.increment_seconds)}"

    def display_label(self) -> str:
        if not self.enabled or self.initial_seconds is None:
            return "Untimed"
        minutes, rem = divmod(self.initial_seconds, 60)
        if rem:
            return f"{minutes}:{rem:02d}+{max(0, self.increment_seconds)}"
        return f"{minutes}+{max(0, self.increment_seconds)}"

    def to_dict(self) -> dict[str, int | None]:
        return {
            "initial_seconds": self.initial_seconds,
            "increment_seconds": self.increment_seconds,
        }

    @classmethod
    def from_dict(cls, data: dict) -> ClockConfig:
        initial = data.get("initial_seconds")
        inc = data.get("increment_seconds", 0)
        return cls(
            initial_seconds=int(initial) if initial is not None else None,
            increment_seconds=max(0, int(inc or 0)),
        )


@dataclass(frozen=True)
class StrengthProfile:
    """Calibrated opponent strength specification."""

    profile_id: str
    label: str
    elo: int | None = None
    skill_level: int | None = None
    depth_cap: int | None = None
    move_time_s: float = 0.8

    def to_dict(self) -> dict[str, str | int | float | None]:
        return {
            "profile_id": self.profile_id,
            "label": self.label,
            "elo": self.elo,
            "skill_level": self.skill_level,
            "depth_cap": self.depth_cap,
            "move_time_s": self.move_time_s,
        }

    @classmethod
    def from_dict(cls, data: dict) -> StrengthProfile:
        elo = data.get("elo")
        skill = data.get("skill_level")
        depth = data.get("depth_cap")
        return cls(
            profile_id=str(data.get("profile_id") or "club"),
            label=str(data.get("label") or "Club"),
            elo=int(elo) if elo is not None else None,
            skill_level=int(skill) if skill is not None else None,
            depth_cap=int(depth) if depth is not None else None,
            move_time_s=float(data.get("move_time_s") or 0.8),
        )


@dataclass(frozen=True)
class GameSetup:
    """Immutable configuration for launching a Play vs Engine match."""

    starting_fen: str = chess.STARTING_FEN
    chess960: bool = False
    player_color: chess.Color | None = chess.WHITE  # None = random on start
    strength: StrengthProfile = field(
        default_factory=lambda: StrengthProfile(
            profile_id="club", label="Club", elo=1500, move_time_s=0.6
        )
    )
    clock: ClockConfig = field(default_factory=lambda: ClockConfig(300, 0))
    show_eval_bar: bool = False
    allow_takebacks: bool = True
    allow_hints: bool = True
    allow_premoves: bool = True
    source: PositionSource = PositionSource.INITIAL

    def to_dict(self) -> dict:
        color_val: str | None = None
        if self.player_color is chess.WHITE:
            color_val = "white"
        elif self.player_color is chess.BLACK:
            color_val = "black"
        return {
            "starting_fen": self.starting_fen,
            "chess960": self.chess960,
            "player_color": color_val,
            "strength": self.strength.to_dict(),
            "clock": self.clock.to_dict(),
            "show_eval_bar": self.show_eval_bar,
            "allow_takebacks": self.allow_takebacks,
            "allow_hints": self.allow_hints,
            "allow_premoves": self.allow_premoves,
            "source": str(self.source),
        }

    @classmethod
    def from_dict(cls, data: dict) -> GameSetup:
        raw_color = data.get("player_color")
        player_color: chess.Color | None = None
        if raw_color == "white":
            player_color = chess.WHITE
        elif raw_color == "black":
            player_color = chess.BLACK
        raw_source = str(data.get("source") or PositionSource.INITIAL)
        try:
            source = PositionSource(raw_source)
        except ValueError:
            source = PositionSource.CUSTOM
        return cls(
            starting_fen=str(data.get("starting_fen") or chess.STARTING_FEN),
            chess960=bool(data.get("chess960", False)),
            player_color=player_color,
            strength=StrengthProfile.from_dict(data.get("strength") or {}),
            clock=ClockConfig.from_dict(data.get("clock") or {}),
            show_eval_bar=bool(data.get("show_eval_bar", False)),
            allow_takebacks=bool(data.get("allow_takebacks", True)),
            allow_hints=bool(data.get("allow_hints", True)),
            allow_premoves=bool(data.get("allow_premoves", True)),
            source=source,
        )


@dataclass(frozen=True)
class SessionStatus:
    """Live status snapshot emitted after every board/session transition."""

    is_active: bool
    is_paused: bool
    turn: chess.Color
    in_check: bool
    result: str | None = None
    termination: str | None = None
    termination_description: str = ""
    winner: chess.Color | None = None
    claimable_draw: str | None = None  # "threefold_repetition" | "fifty_moves" | None
    ply_count: int = 0


@dataclass(frozen=True)
class SessionResult:
    """Terminal summary used to populate the Result Overlay and History export."""

    result: str  # "1-0" | "0-1" | "1/2-1/2"
    termination: str
    description: str
    winner: chess.Color | None
    moves_played: int
    player_color: chess.Color
    opponent_label: str
    pgn: str
    final_eval_cp: int | None = None
    final_eval_mate: int | None = None


@dataclass(frozen=True)
class OngoingGameSummary:
    """Lightweight metadata for the Play & Learn Hub 'Jump Back In' list."""

    session_id: str
    opponent_label: str
    time_control_label: str
    move_count: int
    player_color: chess.Color
    active_clock_ms: int | None
    updated_at: float


@dataclass(frozen=True)
class OngoingGameSnapshot:
    """Full resumable state for an unfinished engine match."""

    session_id: str
    setup: GameSetup
    resolved_player_color: chess.Color
    moves_uci: tuple[str, ...]
    white_remaining_ms: int | None
    black_remaining_ms: int | None
    last_eval_cp: int | None = None
    last_eval_mate: int | None = None
    updated_at: float = 0.0

    def to_summary(self) -> OngoingGameSummary:
        opp = (
            f"Stockfish {self.setup.strength.elo}"
            if self.setup.strength.elo is not None
            else f"Stockfish ({self.setup.strength.label})"
        )
        active_ms = (
            self.white_remaining_ms
            if self.resolved_player_color is chess.WHITE
            else self.black_remaining_ms
        )
        return OngoingGameSummary(
            session_id=self.session_id,
            opponent_label=opp,
            time_control_label=self.setup.clock.display_label(),
            move_count=len(self.moves_uci),
            player_color=self.resolved_player_color,
            active_clock_ms=active_ms,
            updated_at=self.updated_at,
        )

    def to_dict(self) -> dict:
        return {
            "session_id": self.session_id,
            "setup": self.setup.to_dict(),
            "resolved_player_color": (
                "white" if self.resolved_player_color is chess.WHITE else "black"
            ),
            "moves_uci": list(self.moves_uci),
            "white_remaining_ms": self.white_remaining_ms,
            "black_remaining_ms": self.black_remaining_ms,
            "last_eval_cp": self.last_eval_cp,
            "last_eval_mate": self.last_eval_mate,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict) -> OngoingGameSnapshot:
        color = (
            chess.WHITE
            if data.get("resolved_player_color") != "black"
            else chess.BLACK
        )
        return cls(
            session_id=str(data["session_id"]),
            setup=GameSetup.from_dict(data.get("setup") or {}),
            resolved_player_color=color,
            moves_uci=tuple(str(m) for m in (data.get("moves_uci") or ())),
            white_remaining_ms=(
                int(data["white_remaining_ms"])
                if data.get("white_remaining_ms") is not None
                else None
            ),
            black_remaining_ms=(
                int(data["black_remaining_ms"])
                if data.get("black_remaining_ms") is not None
                else None
            ),
            last_eval_cp=(
                int(data["last_eval_cp"])
                if data.get("last_eval_cp") is not None
                else None
            ),
            last_eval_mate=(
                int(data["last_eval_mate"])
                if data.get("last_eval_mate") is not None
                else None
            ),
            updated_at=float(data.get("updated_at") or 0.0),
        )
