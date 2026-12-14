"""Single-source settings metadata and defaults.

Keep this module Qt-free so both the backend config store and the GUI can use it.
"""

from __future__ import annotations

from collections.abc import Iterable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

from src.config.tour.defaults import default_tour_state
from src.constants import (
    COACH_PERSONAS,
    DEFAULT_ACCENT,
    DEFAULT_ANALYSIS_CACHE_MAX_ENTRIES,
    DEFAULT_ANALYSIS_DEPTH,
    DEFAULT_BOARD_TEXTURE,
    DEFAULT_BOARD_TEXTURE_STRENGTH,
    DEFAULT_BOARD_THEME,
    DEFAULT_COACH_PERSONA,
    DEFAULT_ENGINE_HASH_MB,
    DEFAULT_ENGINE_THREADS,
    DEFAULT_EXPLORER_CACHE_TTL_HOURS,
    DEFAULT_LIVE_ANALYSIS_TIME,
    DEFAULT_LIVE_MULTI_PV,
    DEFAULT_MULTI_PV,
    DEFAULT_PROFILE_CACHE_TTL_HOURS,
    EXPLANATION_MAX_TOKENS,
    EXPLANATION_REASONING_EFFORT,
    EXPLANATION_TEMPERATURE,
)

SettingKind = Literal[
    "bool", "int", "float", "text", "path", "secret", "choice", "json"
]
SettingTier = Literal["basic", "advanced", "internal"]
ApplyMode = Literal["live", "save", "restart", "derived"]


@dataclass(frozen=True)
class Choice:
    value: Any
    label: str


@dataclass(frozen=True)
class SettingSpec:
    key: str
    category: str
    subcategory: str
    label: str
    description: str
    kind: SettingKind
    default: Any
    tier: SettingTier = "basic"
    apply: ApplyMode = "save"
    choices: tuple[Choice, ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    secret: bool = False
    nullable: bool = False
    persist_default: bool = True
    ui: bool = True
    metadata: dict[str, Any] = field(default_factory=dict)


_EXTRA_CHOICE_VALUES: dict[str, set[str]] = {
    # Built-in theme bundles beyond the system/light/dark schema choices.
    # Plugin bundles extend this at registration time via register_choice_values.
    "theme_mode": {
        "dracula",
        "oled",
        "parchment",
        "nord",
        "sage",
        "ember",
        "high_contrast",
    },
}


def register_choice_values(key: str, values: Iterable[str]) -> None:
    """Declare additional valid values for an open-ended choice setting.

    Used by the theme registry so registered bundle ids are accepted by
    ConfigManager validation and survive a restart, without turning the
    setting into a free-form string.
    """
    _EXTRA_CHOICE_VALUES.setdefault(key, set()).update(str(v) for v in values)


def allowed_choice_values(spec: SettingSpec) -> set[str]:
    """Schema choices plus any runtime-registered extras for this setting."""
    return {choice.value for choice in spec.choices} | _EXTRA_CHOICE_VALUES.get(
        spec.key, set()
    )


def _specs() -> tuple[SettingSpec, ...]:
    return (
        # ------------------------------------------------------------
        # Analysis / Engine
        # ------------------------------------------------------------
        SettingSpec(
            "engine_path",
            "Analysis",
            "Engine",
            "Stockfish path",
            "Path or command name for the UCI engine binary.",
            "path",
            "stockfish",
            apply="restart",
        ),
        SettingSpec(
            "analysis_preset",
            "Analysis",
            "Engine",
            "Analysis preset",
            "Selected Stockfish performance profile.",
            "choice",
            "light",
            choices=(
                Choice("light", "Light"),
                Choice("balanced", "Balanced"),
                Choice("deep", "Deep"),
                Choice("custom", "Custom"),
            ),
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "engine_threads",
            "Analysis",
            "Engine",
            "Engine threads",
            "CPU threads used by Stockfish. Higher values increase CPU load and power use.",
            "int",
            DEFAULT_ENGINE_THREADS,
            tier="advanced",
            apply="derived",
            minimum=1,
            maximum=64,
            step=1,
            persist_default=False,
        ),
        SettingSpec(
            "engine_hash",
            "Analysis",
            "Engine",
            "Engine hash (MB)",
            "Transposition-table memory used by Stockfish.",
            "int",
            DEFAULT_ENGINE_HASH_MB,
            tier="advanced",
            apply="derived",
            minimum=16,
            maximum=4096,
            step=16,
            persist_default=False,
        ),
        SettingSpec(
            "analysis_depth",
            "Analysis",
            "Full Analysis",
            "Analysis depth",
            "Stockfish search depth for full-game analysis.",
            "int",
            DEFAULT_ANALYSIS_DEPTH,
            minimum=10,
            maximum=25,
            step=1,
        ),
        SettingSpec(
            "time_per_move",
            "Analysis",
            "Full Analysis",
            "Time cap per position",
            "Analysis stops at this time or at the depth above, whichever comes first. "
            "'No cap' searches to the selected depth only.",
            "float",
            1.0,
            nullable=True,
            minimum=0.5,
            maximum=10.0,
            step=0.5,
        ),
        SettingSpec(
            "multi_pv",
            "Analysis",
            "Full Analysis",
            "Multi-PV lines",
            "Number of candidate lines returned by the engine.",
            "int",
            DEFAULT_MULTI_PV,
            tier="advanced",
            apply="restart",
            minimum=1,
            maximum=5,
            step=1,
        ),
        SettingSpec(
            "use_cache",
            "Analysis",
            "Full Analysis",
            "Reuse cached evaluations",
            "Reuse stored engine results for positions already analyzed at the same or higher depth.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "live_analysis_time",
            "Analysis",
            "Live Analysis",
            "Live analysis budget (s)",
            "Time budget per position for the live engine panel.",
            "float",
            DEFAULT_LIVE_ANALYSIS_TIME,
            tier="advanced",
            minimum=0.5,
            maximum=10.0,
            step=0.1,
        ),
        SettingSpec(
            "live_multi_pv",
            "Analysis",
            "Live Analysis",
            "Live engine lines",
            "Candidate lines shown by the live engine in the analysis and explorer panels.",
            "int",
            DEFAULT_LIVE_MULTI_PV,
            tier="advanced",
            apply="live",
            minimum=1,
            maximum=5,
            step=1,
        ),
        SettingSpec(
            "engine_lines_enabled",
            "Analysis",
            "Live Analysis",
            "Show engine lines",
            "Start the live engine lines panel automatically after a move is selected.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "polyglot_book_path",
            "Opening Explorer",
            "Books & Databases",
            "Polyglot book",
            "Optional .bin Polyglot opening book.",
            "path",
            "",
        ),
        SettingSpec(
            "polyglot_books",
            "Opening Explorer",
            "Books & Databases",
            "Polyglot book library",
            "Imported Polyglot books in priority order.",
            "json",
            [],
            tier="advanced",
            ui=False,
        ),
        SettingSpec(
            "polyglot_lookup_mode",
            "Opening Explorer",
            "Books & Databases",
            "Polyglot lookup mode",
            "Use the first matching book or merge all enabled books.",
            "choice",
            "first",
            tier="advanced",
            ui=False,
            choices=(
                Choice("first", "First matching book"),
                Choice("merge", "Merge enabled books"),
            ),
        ),
        SettingSpec(
            "polyglot_explorer_source",
            "Opening Explorer",
            "Books & Databases",
            "Explorer book source",
            "Which opening source the Explorer prefers.",
            "choice",
            "auto",
            tier="advanced",
            ui=False,
            choices=(
                Choice("auto", "Automatic"),
                Choice("lichess", "Lichess"),
                Choice("polyglot", "Polyglot"),
                Choice("eco", "Built-in ECO"),
            ),
        ),
        SettingSpec(
            "polyglot_active_book",
            "Opening Explorer",
            "Books & Databases",
            "Active Polyglot book",
            "Selected library book, or empty for all enabled books.",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "polyglot_books_migrated",
            "Opening Explorer",
            "Books & Databases",
            "Polyglot library migrated",
            "Internal flag for the one-time legacy book path migration.",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        # ------------------------------------------------------------
        # Appearance
        # ------------------------------------------------------------
        SettingSpec(
            "theme_mode",
            "Appearance",
            "Theme & Accent",
            "Theme mode",
            "System, light, or dark application theme.",
            "choice",
            "system",
            apply="live",
            choices=(Choice("system", "System"), Choice("light", "Light"), Choice("dark", "Dark")),
        ),
        SettingSpec(
            "tint_enabled",
            "Appearance",
            "Theme & Accent",
            "Accent tint",
            "Mix the accent colour into window and card surfaces. Available for Light and Dark themes.",
            "bool",
            False,
            apply="live",
        ),
        SettingSpec(
            "accent_mode",
            "Appearance",
            "Theme & Accent",
            "Accent mode",
            "Follow the system accent or use a custom colour.",
            "choice",
            "system",
            apply="live",
            choices=(Choice("system", "System"), Choice("custom", "Custom")),
        ),
        SettingSpec(
            "accent_color",
            "Appearance",
            "Theme & Accent",
            "Accent colour",
            "Custom accent colour in #RRGGBB form.",
            "text",
            DEFAULT_ACCENT,
            apply="live",
        ),
        SettingSpec(
            "toast_position",
            "Appearance",
            "Theme & Accent",
            "Notification position",
            "Corner where floating toast notifications appear.",
            "choice",
            "top_right",
            apply="live",
            choices=(
                Choice("top_right", "Top right"),
                Choice("top_center", "Top center"),
                Choice("top_left", "Top left"),
                Choice("bottom_right", "Bottom right"),
                Choice("bottom_center", "Bottom center"),
                Choice("bottom_left", "Bottom left"),
            ),
        ),
        SettingSpec(
            "icon_style",
            "Appearance",
            "Theme & Accent",
            "Icon style",
            "Icon pack used across buttons, tabs, menus, and navigation.",
            "choice",
            "fontawesome",
            apply="live",
            choices=(
                Choice("fontawesome", "Solid (Font Awesome)"),
                Choice("phosphor", "Outline (Phosphor)"),
            ),
        ),
        SettingSpec(
            "board_theme",
            "Appearance",
            "Board & Pieces",
            "Board theme",
            "Colour theme for both analysis and explorer boards.",
            "choice",
            DEFAULT_BOARD_THEME,
            apply="live",
        ),
        SettingSpec(
            "board_texture",
            "Appearance",
            "Board & Pieces",
            "Board texture",
            "Surface texture overlay applied over the active board theme.",
            "choice",
            DEFAULT_BOARD_TEXTURE,
            apply="live",
        ),
        SettingSpec(
            "board_texture_strength",
            "Appearance",
            "Board & Pieces",
            "Texture strength",
            "Intensity of the board surface texture overlay (0–100%).",
            "int",
            DEFAULT_BOARD_TEXTURE_STRENGTH,
            apply="live",
            minimum=0,
            maximum=100,
            step=5,
        ),
        SettingSpec(
            "piece_theme",
            "Appearance",
            "Board & Pieces",
            "Piece style",
            "Installed SVG piece set.",
            "choice",
            "Standard",
            apply="live",
        ),
        SettingSpec(
            "board_show_coordinates",
            "Appearance",
            "Board & Pieces",
            "Show coordinates",
            "Draw file/rank labels on the board.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "board_show_classification",
            "Appearance",
            "Board & Pieces",
            "Show move quality badges",
            "Show the classification badge on board move overlays.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "board_show_best_move_arrow",
            "Appearance",
            "Board & Pieces",
            "Show best-move arrow",
            "Draw the engine's top move as an arrow in Explorer and variation analysis.",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        SettingSpec(
            "board_show_last_move",
            "Appearance",
            "Board & Pieces",
            "Highlight last move",
            "Tint the squares of the last played move.",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        SettingSpec(
            "board_show_eval_bar",
            "Appearance",
            "Board & Pieces",
            "Show evaluation bar",
            "Show the vertical evaluation bar beside the analysis and explorer boards.",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        SettingSpec(
            "board_wheel_navigation",
            "Appearance",
            "Board & Pieces",
            "Board wheel navigation",
            "Vertical mouse-wheel or trackpad scrolling moves one ply at a time.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "sidebar_start_collapsed",
            "Appearance",
            "Window & Layout",
            "Start sidebar collapsed",
            "Open the main sidebar in its collapsed state.",
            "bool",
            False,
            apply="live",
        ),
        SettingSpec(
            "remember_window_geometry",
            "Appearance",
            "Window & Layout",
            "Remember window layout",
            "Restore the window size and position from the last session.",
            "bool",
            True,
            apply="save",
        ),
        SettingSpec(
            "tooltips_enabled",
            "Appearance",
            "Window & Layout",
            "Tooltips",
            "Show short explanations when hovering over controls.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "motion_mode",
            "Appearance",
            "Window & Layout",
            "Motion",
            "Animation style across the app. System follows the OS reduced-motion preference.",
            "choice",
            "system",
            apply="live",
            choices=(
                Choice("system", "System"),
                Choice("full", "Full"),
                Choice("reduced", "Reduced"),
                Choice("off", "Off"),
            ),
        ),
        SettingSpec(
            "sound_theme",
            "Appearance",
            "Sound & Feedback",
            "Sound theme",
            "Sound pack for every effect. Classic Wood is the default "
            "tournament feel; Stone is hard slate clacks; Soft is muted "
            "felt for quiet sessions.",
            "choice",
            "classic_wood",
            apply="live",
            choices=(
                Choice("classic_wood", "Classic Wood"),
                Choice("stone", "Stone"),
                Choice("soft", "Soft"),
            ),
        ),
        SettingSpec(
            "sound_enabled",
            "Appearance",
            "Sound & Feedback",
            "Sound effects",
            "Master switch for every sound in the app.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "sound_board_enabled",
            "Appearance",
            "Sound & Feedback",
            "Board sounds",
            "Moves, captures, checks, castling, and promotions.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "sound_game_enabled",
            "Appearance",
            "Sound & Feedback",
            "Game sounds",
            "Game start, load, and end cues.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "sound_feedback_enabled",
            "Appearance",
            "Sound & Feedback",
            "Feedback sounds",
            "Analysis-complete and rejected-move cues.",
            "bool",
            True,
            apply="live",
        ),
        SettingSpec(
            "sound_volume",
            "Appearance",
            "Sound & Feedback",
            "Volume",
            "Volume for every sound effect (0–100).",
            "int",
            50,
            apply="live",
            minimum=0,
            maximum=100,
            step=5,
        ),
        SettingSpec(
            "sound_coaching_enabled",
            "Appearance",
            "Sound & Feedback",
            "Coaching sounds",
            "Play a cue for brilliant moves, mistakes, and blunders while "
            "reviewing a game.",
            "bool",
            False,
            apply="live",
        ),
        SettingSpec(
            "history_view_mode",
            "Appearance",
            "Game History",
            "History view",
            "Default layout when Game History opens. The list header toggle "
            "still lets you switch at any time.",
            "choice",
            "compact",
            choices=(
                Choice("compact", "Compact list"),
                Choice("detailed", "Detailed cards"),
            ),
        ),
        SettingSpec(
            "metrics_card_order",
            "Appearance",
            "Dashboard",
            "Dashboard card order",
            "Saved order for the sortable Performance Dashboard chart cards.",
            "json",
            [],
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "import_show_boards",
            "Appearance",
            "Game History",
            "Import board thumbnails",
            "Show mini-board thumbnails in the game import workspace.",
            "bool",
            True,
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "window_state",
            "Appearance",
            "Window & Layout",
            "Window state",
            "Last window geometry.",
            "json",
            {"x": None, "y": None, "width": None, "height": None},
            tier="internal",
            ui=False,
        ),
        # ------------------------------------------------------------
        # Accounts / API
        # ------------------------------------------------------------
        SettingSpec(
            "chesscom_username",
            "Integrations",
            "Chess.com",
            "Chess.com username",
            "Username used for chess.com imports.",
            "text",
            "",
        ),
        SettingSpec(
            "lichess_username",
            "Integrations",
            "Lichess",
            "Lichess username",
            "Username used for Lichess imports.",
            "text",
            "",
        ),
        SettingSpec(
            "lichess_token",
            "Integrations",
            "Lichess",
            "Lichess API token",
            "Optional token for Lichess imports and the online opening explorer: unlocks private archives.",
            "secret",
            "",
            secret=True,
        ),
        SettingSpec(
            "lichess_explorer_enabled",
            "Integrations",
            "Lichess",
            "Online opening explorer",
            "Use the Lichess opening explorer (requires a Lichess token). Falls back to the local Polyglot book when unavailable.",
            "bool",
            True,
        ),
        SettingSpec(
            "api_games_limit",
            "Integrations",
            "Network",
            "Games fetch limit",
            "Maximum number of recent games to fetch (up to 50).",
            "int",
            20,
            minimum=1,
            maximum=50,
            step=1,
        ),
        SettingSpec(
            "profile_cache_ttl_hours",
            "Integrations",
            "Network",
            "Profile cache TTL",
            "How long a fetched player profile stays fresh. Cached profiles are still shown offline.",
            "int",
            DEFAULT_PROFILE_CACHE_TTL_HOURS,
            minimum=1,
            maximum=168,
            step=1,
            nullable=True,
            choices=(
                Choice(1, "1 hour"),
                Choice(6, "6 hours"),
                Choice(24, "24 hours"),
                Choice(168, "7 days"),
                Choice(None, "Never expire"),
            ),
        ),
        SettingSpec(
            "llm_profiles",
            "AI Coach",
            "Providers & Profiles",
            "LLM profiles",
            "Configured OpenAI-compatible providers.",
            "json",
            [],
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "llm_active_profile",
            "AI Coach",
            "Providers & Profiles",
            "Active LLM profile",
            "Currently selected provider profile.",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "explain_llm_for_trivial_moves",
            "AI Coach",
            "Explanations",
            "Explain sound moves",
            "Also explain Best, Excellent, Good, and Book moves.",
            "bool",
            False,
            tier="basic",
        ),
        SettingSpec(
            "coach_persona",
            "AI Coach",
            "Explanations",
            "Coach persona",
            "Choose the tone and depth used for the next Coach explanation.",
            "choice",
            DEFAULT_COACH_PERSONA,
            apply="live",
            choices=tuple(
                Choice(persona_id, persona["label"])
                for persona_id, persona in COACH_PERSONAS.items()
            ),
        ),
        SettingSpec(
            "explain_temperature",
            "AI Coach",
            "Explanations",
            "Explanation temperature",
            "Lower is more literal; higher is more varied. Facts are still "
            "validated, but high values can add noise.",
            "float",
            EXPLANATION_TEMPERATURE,
            tier="advanced",
            minimum=0.0,
            maximum=2.0,
            step=0.1,
        ),
        SettingSpec(
            "explain_max_tokens",
            "AI Coach",
            "Explanations",
            "Max explanation tokens",
            "Caps the reply length. Reasoning models spend hidden tokens, so too "
            "low a value can return an empty explanation.",
            "int",
            EXPLANATION_MAX_TOKENS,
            tier="advanced",
            minimum=256,
            maximum=4096,
            step=128,
        ),
        SettingSpec(
            "explain_reasoning_effort",
            "AI Coach",
            "Explanations",
            "Reasoning effort",
            "Only reasoning models use this. Leave it on Provider default for "
            "models that do not support reasoning effort.",
            "choice",
            EXPLANATION_REASONING_EFFORT,
            tier="advanced",
            choices=(
                Choice("", "Provider default"),
                Choice("low", "Low"),
                Choice("medium", "Medium"),
                Choice("high", "High"),
            ),
        ),
        SettingSpec(
            "explain_cache_ttl_days",
            "Data & Storage",
            "Retention",
            "Explanation cache TTL",
            "How long LLM explanations are reused. 'Never expire' keeps them forever.",
            "int",
            30,
            tier="advanced",
            apply="live",
            minimum=7,
            maximum=365,
            step=1,
            nullable=True,
        ),
        # ------------------------------------------------------------
        # Data & Storage
        # ------------------------------------------------------------
        SettingSpec(
            "explorer_cache_ttl_hours",
            "Data & Storage",
            "Retention",
            "Explorer cache TTL",
            "How long cached opening-explorer responses are reused.",
            "int",
            DEFAULT_EXPLORER_CACHE_TTL_HOURS,
            tier="advanced",
            apply="live",
            minimum=1,
            maximum=8760,
            step=1,
            nullable=True,
        ),
        SettingSpec(
            "analysis_cache_max_entries",
            "Data & Storage",
            "Retention",
            "Cached evaluations kept",
            "Oldest cached engine evaluations are pruned beyond this count.",
            "int",
            DEFAULT_ANALYSIS_CACHE_MAX_ENTRIES,
            tier="advanced",
            apply="live",
            minimum=10000,
            maximum=1000000,
            step=10000,
        ),
        # ------------------------------------------------------------
        # Keyboard / internal UI state
        # ------------------------------------------------------------
        SettingSpec(
            "app_language",
            "Keyboard",
            "Language",
            "Language",
            "Interface language. A new language takes effect after restarting the app.",
            "choice",
            "system",
            apply="restart",
            choices=(Choice("system", "System"), Choice("en", "English")),
        ),
        SettingSpec(
            "shortcut_preset",
            "Keyboard",
            "Presets",
            "Shortcut preset",
            "Standard or Vim navigation bindings.",
            "choice",
            "standard",
            apply="live",
            choices=(Choice("standard", "Standard"), Choice("vim", "Vim")),
        ),
        SettingSpec(
            "settings_mode",
            "General",
            "Updates",
            "Settings mode",
            "Basic or advanced settings visibility.",
            "choice",
            "basic",
            tier="internal",
            ui=False,
            choices=(Choice("basic", "Basic"), Choice("advanced", "Advanced")),
        ),
        SettingSpec(
            "games_analyzed_count",
            "General",
            "Updates",
            "Games analyzed",
            "Internal review-prompt counter.",
            "int",
            0,
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "review_submitted",
            "General",
            "Updates",
            "Review submitted",
            "Internal review-prompt state.",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "review_prompt_dismissed",
            "General",
            "Updates",
            "Review prompt dismissed",
            "Internal review-prompt state.",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "review_next_prompt_count",
            "General",
            "Updates",
            "Next review prompt",
            "Internal review-prompt threshold.",
            "int",
            3,
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "last_update_check",
            "General",
            "Updates",
            "Last update check",
            "Date of the last automatic update check.",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "tour_seen_pages",
            "General",
            "Updates",
            "Seen tour pages",
            "Legacy tour pages already shown; retained for migration.",
            "json",
            {},
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "tours",
            "General",
            "Updates",
            "Guided tour state",
            "Versioned completion and dismissal state for guided tours.",
            "json",
            default_tour_state(),
            tier="internal",
            ui=False,
        ),
        SettingSpec(
            "schema_version",
            "General",
            "Updates",
            "Config schema version",
            "Internal settings schema version.",
            "int",
            1,
            tier="internal",
            ui=False,
        ),
    )


SETTINGS: tuple[SettingSpec, ...] = _specs()
SETTINGS_BY_KEY: dict[str, SettingSpec] = {spec.key: spec for spec in SETTINGS}


def get_spec(key: str) -> SettingSpec | None:
    return SETTINGS_BY_KEY.get(key)


def default_config() -> dict[str, Any]:
    """Build the persisted default map.

    Specs marked ``persist_default=False`` deliberately stay absent so existing
    module-level fallbacks (engine threads/hash) keep working.
    """
    defaults: dict[str, Any] = {}
    for spec in SETTINGS:
        if not spec.persist_default:
            continue
        defaults[spec.key] = deepcopy(spec.default)
    return defaults


# Secret material is moved to secrets.json and never written to config.json.
SECRET_KEYS = frozenset({"lichess_token"})
SECRET_PROFILE_PREFIX = "llm_profile:"
