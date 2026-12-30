import hashlib
import json
import os
import tempfile
from copy import deepcopy
from pathlib import Path

from src.config.analysis_presets import (
    CUSTOM_PRESET,
    MANAGED_KEYS,
    PRESET_KEYS,
    infer_preset,
    matches_preset,
)
from src.config.settings_schema import (
    SECRET_PROFILE_PREFIX,
    allowed_choice_values,
    default_config,
    get_spec,
)
from src.config.tour.state import migrate_state, state_from_legacy
from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir
from src.utils.secrets import SecretStore


class ConfigManager:
    CONFIG_FILE = "config.json"
    SCHEMA_VERSION = 1
    _shared_config = None
    _shared_config_path = None

    # Derived from the settings registry so defaults have one source of truth.
    DEFAULT_CONFIG = default_config()

    _PROVIDER_LABELS = {
        "groq": "Groq",
        "lmstudio": "LM Studio",
        "minimax": "MiniMax",
        "custom": "Custom",
    }

    def __init__(self):
        self.config_path = os.path.join(get_user_data_dir(), self.CONFIG_FILE)
        self.secrets = SecretStore(
            os.path.join(os.path.dirname(self.config_path), SecretStore.FILE)
        )
        if (
            self.__class__._shared_config is None
            or self.__class__._shared_config_path != self.config_path
        ):
            self.__class__._shared_config = self.load_config()
            self.__class__._shared_config_path = self.config_path
        self.config = self.__class__._shared_config

    # ------------------------------------------------------------------
    # Load / save / migration
    # ------------------------------------------------------------------
    def load_config(self):
        if not os.path.exists(self.config_path):
            cfg = deepcopy(self.DEFAULT_CONFIG)
            self._ensure_default_profile(cfg)
            cfg["polyglot_books_migrated"] = True
            return cfg

        try:
            with open(self.config_path) as f:
                data = json.load(f)
        except Exception as e:
            logger.error(f"Failed to load config: {e}")
            cfg = deepcopy(self.DEFAULT_CONFIG)
            self._ensure_default_profile(cfg)
            return cfg

        changed = False
        changed = self._migrate_analysis_preset(data) or changed
        # Run before the defaults pass: once "tours" is seeded, an upgrade can
        # no longer be distinguished from a fresh install.
        changed = self._migrate_tours(data) or changed
        for spec in self.DEFAULT_CONFIG:
            if spec not in data:
                data[spec] = deepcopy(self.DEFAULT_CONFIG[spec])
                changed = True

        changed = self._migrate_legacy_llm(data) or changed
        changed = self._migrate_tinted_theme(data) or changed
        changed = self._migrate_polyglot_books(data) or changed
        changed = self._migrate_secrets(data) or changed
        if "schema_version" not in data:
            data["schema_version"] = self.SCHEMA_VERSION
            changed = True

        if changed:
            self._write_config(data)
        return data

    def _migrate_analysis_preset(self, data: dict) -> bool:
        """Infer the preset once and keep stored preset state truthful."""
        values = {}
        for key in MANAGED_KEYS:
            spec = get_spec(key)
            values[key] = data.get(key, spec.default if spec is not None else None)

        current = data.get("analysis_preset")
        if current in PRESET_KEYS:
            if matches_preset(values, current):
                return False
            data["analysis_preset"] = CUSTOM_PRESET
            return True
        if current == CUSTOM_PRESET:
            return False
        data["analysis_preset"] = infer_preset(values)
        return True

    def _migrate_tours(self, data: dict) -> bool:
        """Normalise the tour state and import legacy seen-page flags once."""
        if "tours" in data:
            state, changed = migrate_state(data.get("tours"))
            if changed:
                data["tours"] = state.to_dict()
            return changed

        legacy = data.get("tour_seen_pages")
        if isinstance(legacy, dict) and any(legacy.values()):
            data["tours"] = state_from_legacy(legacy).to_dict()
            return True
        return False

    def _migrate_legacy_llm(self, data: dict) -> bool:
        """Build the profile list from the pre-profile flat config."""
        if data.get("llm_profiles"):
            return False

        provider = (
            data.get("llm_provider")
            or (data.get("groq_api_key") and "groq")
            or "groq"
        )
        api_key = data.get("llm_api_key", "") or data.get("groq_api_key", "")
        model = data.get("llm_model", "") or data.get("groq_model", "")
        base_url = data.get("llm_base_url", "")
        name = self._PROVIDER_LABELS.get(provider, provider.capitalize())
        data["llm_profiles"] = [
            {
                "name": name,
                "provider": provider,
                "api_key": api_key,
                "model": model or "llama-3.3-70b-versatile",
                "base_url": base_url,
            }
        ]
        data["llm_active_profile"] = name
        logger.info("Config: migrated single LLM config to profile '%s'", name)

        legacy = (
            "groq_api_key",
            "groq_model",
            "llm_api_key",
            "llm_model",
            "llm_provider",
            "llm_base_url",
        )
        for key in legacy:
            data.pop(key, None)
        return True

    def _migrate_tinted_theme(self, data: dict) -> bool:
        """Move the retired standalone Tinted theme to Dark plus tint."""
        if data.get("theme_mode") != "tinted":
            return False
        data["theme_mode"] = "dark"
        data["tint_enabled"] = True
        return True

    def _migrate_polyglot_books(self, data: dict) -> bool:
        """Turn the retired single Polyglot path into a one-book library."""
        changed = False
        legacy = str(data.get("polyglot_book_path") or "").strip()
        if legacy:
            # The library owns book paths after migration. Keeping the old key
            # would resurrect a removed book on the next load.
            data["polyglot_book_path"] = ""
            changed = True

        if data.get("polyglot_books_migrated"):
            return changed

        data["polyglot_books_migrated"] = True
        changed = True
        if legacy and not data.get("polyglot_books"):
            path = Path(legacy).expanduser()
            book_id = hashlib.sha1(
                str(path).encode("utf-8")
            ).hexdigest()[:12]
            data["polyglot_books"] = [
                {
                    "id": f"book-{book_id}",
                    "name": path.stem or "Polyglot Book",
                    "path": str(path),
                    "enabled": True,
                }
            ]
            logger.info("Config: migrated Polyglot path to book library")
        return changed

    def _migrate_secrets(self, data: dict) -> bool:
        """Move legacy inline secrets into secrets.json."""
        changed = False

        token = data.get("lichess_token", "")
        if token:
            self.secrets.set("lichess_token", token)
            if self.secrets.get("lichess_token") == token:
                data["lichess_token"] = ""
                changed = True

        for profile in data.get("llm_profiles", []):
            api_key = profile.get("api_key", "")
            if api_key:
                name = profile.get("name", "")
                secret_key = f"{SECRET_PROFILE_PREFIX}{name}"
                self.secrets.set(secret_key, api_key)
                if self.secrets.get(secret_key) == api_key:
                    profile.pop("api_key", None)
                    changed = True

        return changed

    def _write_config(self, data: dict) -> None:
        payload = deepcopy(data)

        token = payload.get("lichess_token", "")
        if token and self.secrets.get("lichess_token") == token:
            payload["lichess_token"] = ""

        for profile in payload.get("llm_profiles", []):
            api_key = profile.get("api_key", "")
            name = profile.get("name", "")
            if api_key and self.secrets.get(f"{SECRET_PROFILE_PREFIX}{name}") == api_key:
                profile.pop("api_key", None)

        config_path = Path(self.config_path)
        temp_path: Path | None = None
        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=config_path.parent,
                prefix=f".{config_path.name}.",
                suffix=".tmp",
                delete=False,
            ) as f:
                temp_path = Path(f.name)
                json.dump(payload, f, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, config_path)
            temp_path = None
            logger.debug("Configuration saved successfully")
        except Exception as e:
            logger.error(f"Failed to save config: {e}")
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    def _ensure_default_profile(self, cfg: dict) -> None:
        if not cfg.get("llm_profiles"):
            cfg["llm_profiles"] = [
                {
                    "name": "Groq",
                    "provider": "groq",
                    "api_key": "",
                    "model": "llama-3.3-70b-versatile",
                    "base_url": "",
                }
            ]
            cfg["llm_active_profile"] = "Groq"

    # ------------------------------------------------------------------
    # Profiles
    # ------------------------------------------------------------------
    def get_active_profile(self) -> dict:
        profiles = self.get_profiles()
        active_name = self.config.get("llm_active_profile", "")
        if profiles:
            for profile in profiles:
                if profile.get("name") == active_name:
                    return profile
            return profiles[0]
        return {}

    def get_profiles(self) -> list:
        profiles = deepcopy(self.config.get("llm_profiles", []))
        for profile in profiles:
            name = profile.get("name", "")
            profile["api_key"] = self.secrets.get(f"{SECRET_PROFILE_PREFIX}{name}")
        return profiles

    def set_profiles(self, profiles: list, active_name: str = "") -> None:
        sanitized = []
        for profile in profiles:
            entry = dict(profile)
            name = entry.get("name", "")
            self.secrets.set(
                f"{SECRET_PROFILE_PREFIX}{name}", entry.pop("api_key", "")
            )
            sanitized.append(entry)
        self.config["llm_profiles"] = sanitized
        if active_name:
            self.config["llm_active_profile"] = active_name
        self.save_config()

    # ------------------------------------------------------------------
    # Typed accessors
    # ------------------------------------------------------------------
    def _setting_default(self, key: str):
        spec = get_spec(key)
        return spec.default if spec is not None else None

    @property
    def board_theme(self) -> str:
        return self.get_choice("board_theme", str(self._setting_default("board_theme")))

    @property
    def board_texture(self) -> str:
        return self.get_choice(
            "board_texture", str(self._setting_default("board_texture"))
        )

    @property
    def board_texture_strength(self) -> int:
        return self.get_int(
            "board_texture_strength",
            int(self._setting_default("board_texture_strength")),
        )

    @property
    def piece_theme(self) -> str:
        return self.get_choice("piece_theme", str(self._setting_default("piece_theme")))

    @property
    def theme_mode(self) -> str:
        return self.get_choice("theme_mode", str(self._setting_default("theme_mode")))

    @property
    def app_language(self) -> str:
        return self.get_choice(
            "app_language", str(self._setting_default("app_language"))
        )

    @property
    def motion_mode(self) -> str:
        return self.get_choice(
            "motion_mode", str(self._setting_default("motion_mode"))
        )

    @property
    def tint_enabled(self) -> bool:
        return self.get_bool(
            "tint_enabled", bool(self._setting_default("tint_enabled"))
        )

    @property
    def icon_style(self) -> str:
        return self.get_choice(
            "icon_style", str(self._setting_default("icon_style"))
        )

    @property
    def ui_text_scale(self) -> int:
        return int(
            self.get_choice(
                "ui_text_scale", str(self._setting_default("ui_text_scale"))
            )
        )

    @property
    def ui_font_family(self) -> str:
        value = self.get("ui_font_family", self._setting_default("ui_font_family"))
        return str(value or "").strip()

    @property
    def accent_color(self) -> str:
        value = self.get("accent_color", self._setting_default("accent_color"))
        return str(value or "")

    @property
    def accent_mode(self) -> str:
        return self.get_choice("accent_mode", str(self._setting_default("accent_mode")))

    @property
    def toast_position(self) -> str:
        return self.get_choice(
            "toast_position", str(self._setting_default("toast_position"))
        )

    @property
    def sidebar_start_collapsed(self) -> bool:
        return self.get_bool(
            "sidebar_start_collapsed",
            bool(self._setting_default("sidebar_start_collapsed")),
        )

    @property
    def remember_window_geometry(self) -> bool:
        return self.get_bool(
            "remember_window_geometry",
            bool(self._setting_default("remember_window_geometry")),
        )

    @property
    def tooltips_enabled(self) -> bool:
        return self.get_bool(
            "tooltips_enabled",
            bool(self._setting_default("tooltips_enabled")),
        )

    @property
    def window_state(self) -> dict:
        value = self.get("window_state", self._setting_default("window_state") or {})
        return deepcopy(value) if isinstance(value, dict) else {}

    @property
    def sound_enabled(self) -> bool:
        return self.get_bool("sound_enabled", bool(self._setting_default("sound_enabled")))

    @property
    def sound_theme(self) -> str:
        return self.get_choice(
            "sound_theme", str(self._setting_default("sound_theme"))
        )

    @property
    def sound_volume(self) -> int:
        return self.get_int("sound_volume", int(self._setting_default("sound_volume")))

    @property
    def sound_board_enabled(self) -> bool:
        return self.get_bool(
            "sound_board_enabled", bool(self._setting_default("sound_board_enabled"))
        )

    @property
    def sound_game_enabled(self) -> bool:
        return self.get_bool(
            "sound_game_enabled", bool(self._setting_default("sound_game_enabled"))
        )

    @property
    def sound_feedback_enabled(self) -> bool:
        return self.get_bool(
            "sound_feedback_enabled",
            bool(self._setting_default("sound_feedback_enabled")),
        )

    @property
    def sound_coaching_enabled(self) -> bool:
        return self.get_bool(
            "sound_coaching_enabled", bool(self._setting_default("sound_coaching_enabled"))
        )

    @property
    def settings_mode(self) -> str:
        return self.get_choice("settings_mode", str(self._setting_default("settings_mode")))

    @property
    def history_view_mode(self) -> str:
        return self.get_choice(
            "history_view_mode", str(self._setting_default("history_view_mode"))
        )

    @property
    def metrics_card_order(self) -> list:
        value = self.get(
            "metrics_card_order", self._setting_default("metrics_card_order") or []
        )
        return deepcopy(value) if isinstance(value, list) else []

    @property
    def shortcut_preset(self) -> str:
        return self.get_choice(
            "shortcut_preset", str(self._setting_default("shortcut_preset"))
        )

    @property
    def tour_seen_pages(self) -> dict:
        value = self.get("tour_seen_pages", self._setting_default("tour_seen_pages") or {})
        return deepcopy(value) if isinstance(value, dict) else {}

    @property
    def tours(self) -> dict:
        value = self.get("tours", self._setting_default("tours") or {})
        return deepcopy(value) if isinstance(value, dict) else {}

    def set_tours(self, value: dict) -> None:
        state, _changed = migrate_state(value)
        self.set("tours", state.to_dict())

    @property
    def import_show_boards(self) -> bool:
        return self.get_bool(
            "import_show_boards", bool(self._setting_default("import_show_boards"))
        )

    # ------------------------------------------------------------------
    # Accounts / prompts accessors
    # ------------------------------------------------------------------
    @property
    def chesscom_username(self) -> str:
        return str(
            self.get("chesscom_username", self._setting_default("chesscom_username"))
            or ""
        )

    @property
    def lichess_username(self) -> str:
        return str(
            self.get("lichess_username", self._setting_default("lichess_username")) or ""
        )

    @property
    def player_usernames(self) -> tuple[str, ...]:
        """Configured usernames, stripped and casefolded for comparison."""
        names = (self.chesscom_username, self.lichess_username)
        return tuple(name.strip().casefold() for name in names if name.strip())

    @property
    def lichess_token(self) -> str:
        return str(
            self.get("lichess_token", self._setting_default("lichess_token")) or ""
        )

    @property
    def lichess_explorer_enabled(self) -> bool:
        return self.get_bool(
            "lichess_explorer_enabled",
            bool(self._setting_default("lichess_explorer_enabled")),
        )

    @property
    def llm_profiles(self) -> list[dict]:
        value = self.get("llm_profiles", self._setting_default("llm_profiles") or [])
        return value if isinstance(value, list) else []

    @property
    def llm_active_profile(self) -> str:
        return str(
            self.get("llm_active_profile", self._setting_default("llm_active_profile"))
            or ""
        )

    @property
    def explain_temperature(self) -> float:
        return self.get_float(
            "explain_temperature", float(self._setting_default("explain_temperature"))
        )

    @property
    def explain_max_tokens(self) -> int:
        return self.get_int(
            "explain_max_tokens", int(self._setting_default("explain_max_tokens"))
        )

    @property
    def explain_reasoning_effort(self) -> str:
        return self.get_choice(
            "explain_reasoning_effort",
            str(self._setting_default("explain_reasoning_effort") or ""),
        )

    @property
    def last_update_check(self) -> str:
        return str(
            self.get("last_update_check", self._setting_default("last_update_check"))
            or ""
        )

    @property
    def games_analyzed_count(self) -> int:
        return self.get_int(
            "games_analyzed_count", int(self._setting_default("games_analyzed_count"))
        )

    @property
    def review_submitted(self) -> bool:
        return self.get_bool(
            "review_submitted", bool(self._setting_default("review_submitted"))
        )

    @property
    def review_prompt_dismissed(self) -> bool:
        return self.get_bool(
            "review_prompt_dismissed",
            bool(self._setting_default("review_prompt_dismissed")),
        )

    @property
    def review_next_prompt_count(self) -> int:
        return self.get_int(
            "review_next_prompt_count",
            int(self._setting_default("review_next_prompt_count")),
        )

    # ------------------------------------------------------------------
    # Engine / analysis accessors
    # ------------------------------------------------------------------
    @property
    def engine_path(self) -> str:
        return str(self.get("engine_path", self._setting_default("engine_path")) or "")

    @property
    def polyglot_book_path(self) -> str:
        return str(
            self.get("polyglot_book_path", self._setting_default("polyglot_book_path"))
            or ""
        )

    @property
    def polyglot_books(self) -> list[dict]:
        value = self.get(
            "polyglot_books", self._setting_default("polyglot_books") or []
        )
        return value if isinstance(value, list) else []

    @property
    def polyglot_lookup_mode(self) -> str:
        return self.get_choice(
            "polyglot_lookup_mode",
            str(self._setting_default("polyglot_lookup_mode") or "first"),
        )

    @property
    def polyglot_explorer_source(self) -> str:
        return self.get_choice(
            "polyglot_explorer_source",
            str(self._setting_default("polyglot_explorer_source") or "auto"),
        )

    @property
    def polyglot_active_book(self) -> str:
        return str(
            self.get(
                "polyglot_active_book",
                self._setting_default("polyglot_active_book"),
            )
            or ""
        )

    @property
    def engine_threads(self) -> int:
        return self.get_int("engine_threads", int(self._setting_default("engine_threads")))

    @property
    def analysis_preset(self) -> str:
        return self.get_choice(
            "analysis_preset", str(self._setting_default("analysis_preset"))
        )

    @property
    def engine_hash(self) -> int:
        return self.get_int("engine_hash", int(self._setting_default("engine_hash")))

    @property
    def analysis_depth(self) -> int:
        return self.get_int(
            "analysis_depth", int(self._setting_default("analysis_depth"))
        )

    @property
    def multi_pv(self) -> int:
        return self.get_int("multi_pv", int(self._setting_default("multi_pv")))

    @property
    def time_per_move(self) -> float | None:
        value = self.get("time_per_move", self._setting_default("time_per_move"))
        if value is None:
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            fallback = self._setting_default("time_per_move")
            return float(fallback) if fallback is not None else None

    @property
    def use_cache(self) -> bool:
        return self.get_bool("use_cache", bool(self._setting_default("use_cache")))

    @property
    def engine_lines_enabled(self) -> bool:
        return self.get_bool(
            "engine_lines_enabled", bool(self._setting_default("engine_lines_enabled"))
        )

    @property
    def live_analysis_time(self) -> float:
        return self.get_float(
            "live_analysis_time", float(self._setting_default("live_analysis_time"))
        )

    @property
    def live_multi_pv(self) -> int:
        return self.get_int(
            "live_multi_pv", int(self._setting_default("live_multi_pv"))
        )

    @property
    def coach_persona(self) -> str:
        return self.get_choice(
            "coach_persona", str(self._setting_default("coach_persona"))
        )

    @property
    def explain_llm_for_trivial_moves(self) -> bool:
        return self.get_bool(
            "explain_llm_for_trivial_moves",
            bool(self._setting_default("explain_llm_for_trivial_moves")),
        )

    @property
    def explain_cache_ttl_days(self) -> int | None:
        return self._nullable_int("explain_cache_ttl_days")

    @property
    def analysis_cache_max_entries(self) -> int:
        return self.get_int(
            "analysis_cache_max_entries",
            int(self._setting_default("analysis_cache_max_entries")),
        )

    @property
    def explorer_cache_ttl_hours(self) -> int | None:
        return self._nullable_int("explorer_cache_ttl_hours")

    @property
    def profile_cache_ttl_hours(self) -> int | None:
        return self._nullable_int("profile_cache_ttl_hours")

    @property
    def api_games_limit(self) -> int:
        return self.get_int(
            "api_games_limit", int(self._setting_default("api_games_limit"))
        )

    def _nullable_int(self, key: str) -> int | None:
        value = self.get(key, self._setting_default(key))
        if value is None:
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            fallback = self._setting_default(key)
            return int(fallback) if fallback is not None else None

    # ------------------------------------------------------------------
    # Public accessors
    # ------------------------------------------------------------------
    def reload_config(self):
        self.secrets.reload()
        new_data = self.load_config()
        if self.__class__._shared_config is not None:
            self.__class__._shared_config.clear()
            self.__class__._shared_config.update(new_data)
        else:
            self.__class__._shared_config = new_data
        self.config = self.__class__._shared_config

    def save_config(self):
        self._migrate_secrets(self.config)
        self._write_config(self.config)

    def get(self, key, default=None):
        if key == "llm_profiles":
            return self.get_profiles()
        if key == "lichess_token":
            return self.secrets.get("lichess_token", default or "")
        return self.config.get(key, default)

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return default

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get(key, default))
        except (TypeError, ValueError):
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(self.get(key, default))
        except (TypeError, ValueError):
            return default

    def get_choice(self, key: str, default: str = "") -> str:
        spec = get_spec(key)
        value = str(self.get(key, default))
        if spec and spec.choices and value not in allowed_choice_values(spec):
            return default
        return value

    def set(self, key, value):
        if key == "llm_profiles":
            self.set_profiles(value)
            return
        if key == "lichess_token":
            self.secrets.set("lichess_token", value or "")
            self.config[key] = ""
            return
        self.config[key] = self._coerce(key, value)
        self.save_config()

    def set_many(self, values: dict) -> None:
        """Persist several validated settings with a single config write."""
        for key, value in values.items():
            self.config[key] = self._coerce(key, value)
        self.save_config()

    def _coerce(self, key: str, value):
        """Validate/coerce known settings against the registry."""
        spec = get_spec(key)
        if spec is None:
            return value
        try:
            if spec.kind == "bool":
                if not isinstance(value, bool):
                    raise ValueError("expected bool")
                return value
            if spec.kind in {"int", "float"} and value is None:
                if spec.nullable:
                    return None
                raise ValueError("expected a number, got None")
            if spec.kind == "int":
                if isinstance(value, bool):
                    raise ValueError("bool is not an int setting")
                number = int(value)
                if spec.minimum is not None:
                    number = max(int(spec.minimum), number)
                if spec.maximum is not None:
                    number = min(int(spec.maximum), number)
                return number
            if spec.kind == "float":
                number = float(value)
                if spec.minimum is not None:
                    number = max(float(spec.minimum), number)
                if spec.maximum is not None:
                    number = min(float(spec.maximum), number)
                return number
            if spec.kind == "choice":
                if (
                    spec.choices
                    and value not in allowed_choice_values(spec)
                ):
                    raise ValueError(
                        f"expected one of {sorted(allowed_choice_values(spec))}"
                    )
                return value
            if spec.kind in {"text", "path", "secret", "json"}:
                return value
        except (TypeError, ValueError) as exc:
            logger.warning("Config: invalid value for %s (%r): %s", key, value, exc)
            return self.config.get(key, spec.default)
        return value
