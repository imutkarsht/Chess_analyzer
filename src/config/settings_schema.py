"""Single-source settings metadata and defaults.

Keep this module Qt-free so both the backend config store and the GUI can use it.
``SettingSpec.label``, ``SettingSpec.description``, and ``Choice.label`` store
catalog keys rather than English display strings; UI layers resolve them via ``tr()``.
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
    DEFAULT_UI_FONT_FAMILY,
    DEFAULT_UI_TEXT_SCALE,
    EXPLANATION_MAX_TOKENS,
    EXPLANATION_REASONING_EFFORT,
    EXPLANATION_TEMPERATURE,
    UI_TEXT_SCALE_PRESETS,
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


def choice_slug(value: Any) -> str:
    """Canonical key segment for a Choice value."""
    if value is None:
        return "never"
    if value == "":
        return "default"
    return str(value).lower()


def _spec(
    key: str,
    category: str,
    subcategory: str,
    kind: SettingKind,
    default: Any,
    *,
    choices: Iterable[Any] = (),
    tier: SettingTier = "basic",
    apply: ApplyMode = "save",
    minimum: float | None = None,
    maximum: float | None = None,
    step: float | None = None,
    secret: bool = False,
    nullable: bool = False,
    persist_default: bool = True,
    ui: bool = True,
    metadata: dict[str, Any] | None = None,
) -> SettingSpec:
    return SettingSpec(
        key=key,
        category=category,
        subcategory=subcategory,
        label=f"settings.{key}.label",
        description=f"settings.{key}.description",
        kind=kind,
        default=default,
        tier=tier,
        apply=apply,
        choices=tuple(
            Choice(val, f"settings.{key}.choice.{choice_slug(val)}")
            for val in choices
        ),
        minimum=minimum,
        maximum=maximum,
        step=step,
        secret=secret,
        nullable=nullable,
        persist_default=persist_default,
        ui=ui,
        metadata={} if metadata is None else metadata,
    )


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
        # Analysis / Engine
        _spec("engine_path", "analysis", "engine", "path", "stockfish", apply="restart"),
        _spec(
            "analysis_preset",
            "analysis",
            "engine",
            "choice",
            "light",
            choices=("light", "balanced", "deep", "custom"),
            tier="internal",
            ui=False,
        ),
        _spec(
            "engine_threads",
            "analysis",
            "engine",
            "int",
            DEFAULT_ENGINE_THREADS,
            tier="advanced",
            apply="derived",
            minimum=1,
            maximum=64,
            step=1,
            persist_default=False,
        ),
        _spec(
            "engine_hash",
            "analysis",
            "engine",
            "int",
            DEFAULT_ENGINE_HASH_MB,
            tier="advanced",
            apply="derived",
            minimum=16,
            maximum=4096,
            step=16,
            persist_default=False,
        ),
        _spec(
            "analysis_depth",
            "analysis",
            "full_analysis",
            "int",
            DEFAULT_ANALYSIS_DEPTH,
            minimum=10,
            maximum=25,
            step=1,
        ),
        _spec(
            "time_per_move",
            "analysis",
            "full_analysis",
            "float",
            1.0,
            nullable=True,
            minimum=0.5,
            maximum=10.0,
            step=0.5,
        ),
        _spec(
            "multi_pv",
            "analysis",
            "full_analysis",
            "int",
            DEFAULT_MULTI_PV,
            tier="advanced",
            apply="restart",
            minimum=1,
            maximum=5,
            step=1,
        ),
        _spec("use_cache", "analysis", "full_analysis", "bool", True, apply="live"),
        _spec(
            "play_auto_save_games",
            "play_learn",
            "play_learn",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "play_include_in_stats",
            "play_learn",
            "play_learn",
            "bool",
            False,
            apply="live",
        ),
        _spec(
            "play_default_elo",
            "play_learn",
            "play_learn",
            "int",
            1500,
            apply="live",
            minimum=600,
            maximum=3200,
            step=100,
        ),
        _spec(
            "play_default_clock",
            "play_learn",
            "play_learn",
            "choice",
            "5+0",
            apply="live",
            choices=("none", "1+0", "3+2", "5+0", "10+0"),
        ),
        _spec(
            "play_default_eval_bar",
            "play_learn",
            "play_learn",
            "bool",
            False,
            apply="live",
        ),
        _spec(
            "play_default_premoves",
            "play_learn",
            "play_learn",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "play_default_takebacks",
            "play_learn",
            "play_learn",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "play_batch_size",
            "play_learn",
            "play_learn",
            "choice",
            20,
            apply="live",
            choices=(10, 20, 30),
        ),
        _spec(
            "play_hide_solved_default",
            "play_learn",
            "play_learn",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "play_animate_intro",
            "play_learn",
            "play_learn",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "live_analysis_time",
            "analysis",
            "live_analysis",
            "float",
            DEFAULT_LIVE_ANALYSIS_TIME,
            tier="advanced",
            minimum=0.5,
            maximum=10.0,
            step=0.1,
        ),
        _spec(
            "live_multi_pv",
            "analysis",
            "live_analysis",
            "int",
            DEFAULT_LIVE_MULTI_PV,
            tier="advanced",
            apply="live",
            minimum=1,
            maximum=5,
            step=1,
        ),
        _spec(
            "engine_lines_enabled",
            "analysis",
            "live_analysis",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "polyglot_book_path",
            "opening_explorer",
            "books_databases",
            "path",
            "",
        ),
        _spec(
            "polyglot_books",
            "opening_explorer",
            "books_databases",
            "json",
            [],
            tier="advanced",
            ui=False,
        ),
        _spec(
            "polyglot_lookup_mode",
            "opening_explorer",
            "books_databases",
            "choice",
            "first",
            tier="advanced",
            ui=False,
            choices=("first", "merge"),
        ),
        _spec(
            "polyglot_explorer_source",
            "opening_explorer",
            "books_databases",
            "choice",
            "auto",
            tier="advanced",
            ui=False,
            choices=("auto", "lichess", "polyglot", "eco"),
        ),
        _spec(
            "polyglot_active_book",
            "opening_explorer",
            "books_databases",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        _spec(
            "polyglot_books_migrated",
            "opening_explorer",
            "books_databases",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        # Appearance
        _spec(
            "theme_mode",
            "appearance",
            "theme_accent",
            "choice",
            "system",
            apply="live",
            choices=("system", "light", "dark"),
        ),
        _spec(
            "tint_enabled",
            "appearance",
            "theme_accent",
            "bool",
            False,
            apply="live",
        ),
        _spec(
            "accent_mode",
            "appearance",
            "theme_accent",
            "choice",
            "system",
            apply="live",
            choices=("system", "custom"),
        ),
        _spec(
            "accent_color",
            "appearance",
            "theme_accent",
            "text",
            DEFAULT_ACCENT,
            apply="live",
        ),
        _spec(
            "toast_position",
            "appearance",
            "theme_accent",
            "choice",
            "top_right",
            apply="live",
            choices=(
                "top_right",
                "top_center",
                "top_left",
                "bottom_right",
                "bottom_center",
                "bottom_left",
            ),
        ),
        _spec(
            "icon_style",
            "appearance",
            "theme_accent",
            "choice",
            "fontawesome",
            apply="live",
            choices=("fontawesome", "phosphor"),
        ),
        _spec(
            "ui_text_scale",
            "appearance",
            "theme_accent",
            "choice",
            DEFAULT_UI_TEXT_SCALE,
            apply="live",
            choices=UI_TEXT_SCALE_PRESETS,
        ),
        _spec(
            "ui_font_family",
            "appearance",
            "theme_accent",
            "text",
            DEFAULT_UI_FONT_FAMILY,
            apply="live",
        ),
        _spec(
            "board_theme",
            "board_sound",
            "board_pieces",
            "choice",
            DEFAULT_BOARD_THEME,
            apply="live",
        ),
        _spec(
            "board_texture",
            "board_sound",
            "board_pieces",
            "choice",
            DEFAULT_BOARD_TEXTURE,
            apply="live",
        ),
        _spec(
            "board_texture_strength",
            "board_sound",
            "board_pieces",
            "int",
            DEFAULT_BOARD_TEXTURE_STRENGTH,
            apply="live",
            minimum=0,
            maximum=100,
            step=5,
        ),
        _spec(
            "piece_theme",
            "board_sound",
            "board_pieces",
            "choice",
            "Standard",
            apply="live",
        ),
        _spec(
            "board_show_coordinates",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "board_show_classification",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "board_show_best_move_arrow",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        _spec(
            "board_show_last_move",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        _spec(
            "board_show_eval_bar",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            tier="advanced",
            apply="live",
        ),
        _spec(
            "board_wheel_navigation",
            "board_sound",
            "board_pieces",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "sidebar_start_collapsed",
            "appearance",
            "window_layout",
            "bool",
            False,
            apply="live",
        ),
        _spec(
            "remember_window_geometry",
            "appearance",
            "window_layout",
            "bool",
            True,
            apply="save",
        ),
        _spec(
            "tooltips_enabled",
            "appearance",
            "window_layout",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "motion_mode",
            "appearance",
            "window_layout",
            "choice",
            "system",
            apply="live",
            choices=("system", "full", "reduced", "off"),
        ),
        _spec(
            "sound_theme",
            "board_sound",
            "sound_feedback",
            "choice",
            "classic_wood",
            apply="live",
            choices=("classic_wood", "stone", "soft"),
        ),
        _spec(
            "sound_enabled",
            "board_sound",
            "sound_feedback",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "sound_board_enabled",
            "board_sound",
            "sound_feedback",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "sound_game_enabled",
            "board_sound",
            "sound_feedback",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "sound_feedback_enabled",
            "board_sound",
            "sound_feedback",
            "bool",
            True,
            apply="live",
        ),
        _spec(
            "sound_volume",
            "board_sound",
            "sound_feedback",
            "int",
            50,
            apply="live",
            minimum=0,
            maximum=100,
            step=5,
        ),
        _spec(
            "sound_coaching_enabled",
            "board_sound",
            "sound_feedback",
            "bool",
            False,
            apply="live",
        ),
        _spec(
            "history_view_mode",
            "appearance",
            "game_history",
            "choice",
            "compact",
            choices=("compact", "detailed"),
        ),
        _spec(
            "metrics_card_order",
            "appearance",
            "dashboard",
            "json",
            [],
            tier="internal",
            ui=False,
        ),
        _spec(
            "import_show_boards",
            "appearance",
            "game_history",
            "bool",
            True,
            tier="internal",
            ui=False,
        ),
        _spec(
            "window_state",
            "appearance",
            "window_layout",
            "json",
            {"x": None, "y": None, "width": None, "height": None},
            tier="internal",
            ui=False,
        ),
        # Accounts / Integrations
        _spec("chesscom_username", "integrations", "chesscom", "text", ""),
        _spec("lichess_username", "integrations", "lichess", "text", ""),
        _spec("lichess_token", "integrations", "lichess", "secret", "", secret=True),
        _spec("lichess_explorer_enabled", "integrations", "lichess", "bool", True),
        _spec(
            "api_games_limit",
            "integrations",
            "network",
            "int",
            20,
            minimum=1,
            maximum=50,
            step=1,
        ),
        _spec(
            "profile_cache_ttl_hours",
            "integrations",
            "network",
            "int",
            DEFAULT_PROFILE_CACHE_TTL_HOURS,
            minimum=1,
            maximum=168,
            step=1,
            nullable=True,
            choices=(1, 6, 24, 168, None),
        ),
        # AI Coach
        _spec(
            "llm_profiles",
            "ai_coach",
            "providers_profiles",
            "json",
            [],
            tier="internal",
            ui=False,
        ),
        _spec(
            "llm_active_profile",
            "ai_coach",
            "providers_profiles",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        _spec(
            "explain_llm_for_trivial_moves",
            "ai_coach",
            "explanations",
            "bool",
            False,
            tier="basic",
        ),
        _spec(
            "coach_persona",
            "ai_coach",
            "explanations",
            "choice",
            DEFAULT_COACH_PERSONA,
            apply="live",
            choices=COACH_PERSONAS,
        ),
        _spec(
            "explain_temperature",
            "ai_coach",
            "explanations",
            "float",
            EXPLANATION_TEMPERATURE,
            tier="advanced",
            minimum=0.0,
            maximum=2.0,
            step=0.1,
        ),
        _spec(
            "explain_max_tokens",
            "ai_coach",
            "explanations",
            "int",
            EXPLANATION_MAX_TOKENS,
            tier="advanced",
            minimum=256,
            maximum=4096,
            step=128,
        ),
        _spec(
            "explain_reasoning_effort",
            "ai_coach",
            "explanations",
            "choice",
            EXPLANATION_REASONING_EFFORT,
            tier="advanced",
            choices=("", "low", "medium", "high"),
        ),
        # Data & Storage
        _spec(
            "explain_cache_ttl_days",
            "data_storage",
            "retention",
            "int",
            30,
            tier="advanced",
            apply="live",
            minimum=7,
            maximum=365,
            step=1,
            nullable=True,
        ),
        _spec(
            "explorer_cache_ttl_hours",
            "data_storage",
            "retention",
            "int",
            DEFAULT_EXPLORER_CACHE_TTL_HOURS,
            tier="advanced",
            apply="live",
            minimum=1,
            maximum=8760,
            step=1,
            nullable=True,
        ),
        _spec(
            "analysis_cache_max_entries",
            "data_storage",
            "retention",
            "int",
            DEFAULT_ANALYSIS_CACHE_MAX_ENTRIES,
            tier="advanced",
            apply="live",
            minimum=10000,
            maximum=1000000,
            step=10000,
        ),
        # Appearance / Language & Internal state
        _spec(
            "app_language",
            "appearance",
            "language",
            "choice",
            "system",
            apply="restart",
            choices=("system", "en"),
        ),
        _spec(
            "shortcut_preset",
            "keyboard",
            "presets",
            "choice",
            "standard",
            apply="live",
            choices=("standard", "vim"),
        ),
        _spec(
            "settings_mode",
            "general",
            "updates",
            "choice",
            "basic",
            tier="internal",
            ui=False,
            choices=("basic", "advanced"),
        ),
        _spec(
            "games_analyzed_count",
            "general",
            "updates",
            "int",
            0,
            tier="internal",
            ui=False,
        ),
        _spec(
            "review_submitted",
            "general",
            "updates",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        _spec(
            "review_prompt_dismissed",
            "general",
            "updates",
            "bool",
            False,
            tier="internal",
            ui=False,
        ),
        _spec(
            "review_next_prompt_count",
            "general",
            "updates",
            "int",
            3,
            tier="internal",
            ui=False,
        ),
        _spec(
            "last_update_check",
            "general",
            "updates",
            "text",
            "",
            tier="internal",
            ui=False,
        ),
        _spec(
            "tour_seen_pages",
            "general",
            "updates",
            "json",
            {},
            tier="internal",
            ui=False,
        ),
        _spec(
            "tours",
            "general",
            "updates",
            "json",
            default_tour_state(),
            tier="internal",
            ui=False,
        ),
        _spec(
            "schema_version",
            "general",
            "updates",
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
