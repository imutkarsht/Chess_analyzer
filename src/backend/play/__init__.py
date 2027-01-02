# SPDX-License-Identifier: GPL-3.0-only
"""Qt-free backend domain package for Play & Learn."""

from src.backend.play.drivers import (
    EngineMatchDriver,
    PuzzleDriver,
    RetryMistakesDriver,
)
from src.backend.play.mistakes import (
    MistakeCorpusReport,
    MistakeItem,
    extract_mistakes_from_games,
    filter_and_sort_mistakes,
    game_has_user_mistakes,
    grade_mistake_attempt,
)
from src.backend.play.models import (
    ClockConfig,
    GameSetup,
    OngoingGameSnapshot,
    OngoingGameSummary,
    PlayMode,
    PositionSource,
    SessionResult,
    SessionStatus,
    StrengthProfile,
)
from src.backend.play.ongoing_store import (
    MAX_ONGOING_SESSIONS,
    OngoingSessionStore,
)
from src.backend.play.position_editor import (
    PositionValidation,
    clear_board,
    set_piece_at,
    validate_fen,
    validate_position,
)
from src.backend.play.progress_store import (
    PROGRESS_FILENAME,
    MistakeStats,
    PlayProgressStore,
    PuzzleStats,
)
from src.backend.play.puzzles import (
    PuzzleCorpusReport,
    PuzzleItem,
    extract_puzzles_from_games,
    filter_and_sort_puzzles,
    grade_puzzle_move,
)
from src.backend.play.session import (
    DriverAction,
    PlayModeDriver,
    PlaySession,
    build_pgn_from_board,
)
from src.backend.play.strength import (
    STRENGTH_PRESETS,
    label_for_elo,
    preset_by_id,
    profile_for_elo,
    uci_options_for,
)

__all__ = [
    "ClockConfig",
    "DriverAction",
    "EngineMatchDriver",
    "GameSetup",
    "MAX_ONGOING_SESSIONS",
    "MistakeCorpusReport",
    "MistakeItem",
    "MistakeStats",
    "OngoingGameSnapshot",
    "OngoingGameSummary",
    "OngoingSessionStore",
    "PROGRESS_FILENAME",
    "PlayMode",
    "PlayModeDriver",
    "PlayProgressStore",
    "PlaySession",
    "PositionSource",
    "PositionValidation",
    "PuzzleCorpusReport",
    "PuzzleDriver",
    "PuzzleItem",
    "PuzzleStats",
    "RetryMistakesDriver",
    "STRENGTH_PRESETS",
    "SessionResult",
    "SessionStatus",
    "StrengthProfile",
    "build_pgn_from_board",
    "clear_board",
    "extract_mistakes_from_games",
    "extract_puzzles_from_games",
    "filter_and_sort_mistakes",
    "filter_and_sort_puzzles",
    "game_has_user_mistakes",
    "grade_mistake_attempt",
    "grade_puzzle_move",
    "label_for_elo",
    "preset_by_id",
    "profile_for_elo",
    "set_piece_at",
    "uci_options_for",
    "validate_fen",
    "validate_position",
]
