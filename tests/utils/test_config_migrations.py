"""Tests for upgrade-safe config migration and typed accessors."""

import json

import pytest

from src.config.settings_schema import SECRET_PROFILE_PREFIX
from src.utils.config import ConfigManager
from src.utils.secrets import SecretStore


@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    """Isolate config and secrets files, and reset the shared config cache."""
    monkeypatch.setattr("src.utils.config.get_user_data_dir", lambda: str(tmp_path))
    ConfigManager._shared_config = None
    ConfigManager._shared_config_path = None
    yield tmp_path
    ConfigManager._shared_config = None
    ConfigManager._shared_config_path = None


def _write_config(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def _saved_config(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_legacy_flat_llm_config_becomes_a_profile(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {"groq_api_key": "gsk_legacy", "groq_model": "llama-3.3-70b-versatile"},
    )

    manager = ConfigManager()

    profile = manager.get_active_profile()
    assert profile["name"] == "Groq"
    assert profile["provider"] == "groq"
    assert profile["api_key"] == "gsk_legacy"
    assert profile["model"] == "llama-3.3-70b-versatile"
    assert manager.get("groq_api_key") is None

    saved = _saved_config(config_file)
    assert saved["llm_active_profile"] == "Groq"
    assert "api_key" not in saved["llm_profiles"][0]
    assert "groq_api_key" not in saved


def test_retired_tinted_theme_migrates_to_dark_with_tint(config_dir):
    config_file = config_dir / "config.json"
    _write_config(config_file, {"theme_mode": "tinted"})

    manager = ConfigManager()

    assert manager.theme_mode == "dark"
    assert manager.tint_enabled is True
    saved = _saved_config(config_file)
    assert saved["theme_mode"] == "dark"
    assert saved["tint_enabled"] is True


def test_profile_list_is_not_migrated_twice(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {
            "llm_profiles": [
                {"name": "Work", "provider": "openai", "model": "gpt-4o", "api_key": ""}
            ],
            "llm_active_profile": "Work",
        },
    )

    manager = ConfigManager()

    assert manager.get_active_profile()["name"] == "Work"
    assert manager.get_active_profile()["provider"] == "openai"


def test_inline_lichess_token_moves_to_the_secret_store(config_dir):
    config_file = config_dir / "config.json"
    _write_config(config_file, {"lichess_token": "lip_inline"})

    manager = ConfigManager()

    assert manager.get("lichess_token") == "lip_inline"
    assert _saved_config(config_file)["lichess_token"] == ""

    manager.set("lichess_token", "lip_new")

    assert manager.get("lichess_token") == "lip_new"
    assert _saved_config(config_file)["lichess_token"] == ""


def test_set_profiles_keeps_keys_out_of_config_file(config_dir):
    manager = ConfigManager()

    manager.set_profiles(
        [
            {"name": "Work", "provider": "openai", "api_key": "sk-work", "model": "gpt-4o"},
            {"name": "Home", "provider": "groq", "api_key": "gsk-home", "model": "llama"},
        ],
        active_name="Home",
    )

    saved = _saved_config(config_dir / "config.json")
    assert [profile["name"] for profile in saved["llm_profiles"]] == ["Work", "Home"]
    assert all("api_key" not in profile for profile in saved["llm_profiles"])
    assert manager.get_active_profile()["name"] == "Home"
    assert manager.get("llm_profiles")[0]["api_key"] == "sk-work"

    store = SecretStore(str(config_dir / SecretStore.FILE))
    assert store.get(f"{SECRET_PROFILE_PREFIX}Work") == "sk-work"


def test_missing_active_profile_falls_back_to_first(config_dir):
    manager = ConfigManager()

    manager.set_profiles(
        [{"name": "Only", "provider": "groq", "api_key": "", "model": "llama"}],
        active_name="Deleted",
    )

    assert manager.get_active_profile()["name"] == "Only"


def test_save_failure_is_logged_not_raised(config_dir, mocker):
    manager = ConfigManager()
    error_log = mocker.patch("src.utils.config.logger.error")
    mocker.patch(
        "src.utils.config.tempfile.NamedTemporaryFile",
        side_effect=OSError("read-only filesystem"),
    )

    manager.set("theme", "dark")

    assert error_log.called


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, True), (0, False), (1, True), (" YES ", True), ("off", False), (None, True)],
)
def test_get_bool_coerces_stored_values(config_dir, value, expected):
    manager = ConfigManager()
    manager.config["custom_flag"] = value

    assert manager.get_bool("custom_flag", default=True) is expected


@pytest.mark.parametrize(
    ("value", "default", "expected"), [("12", 0, 12), (3.9, 0, 3), (None, 7, 7), ("x", 7, 7)]
)
def test_get_int_falls_back_for_invalid_values(config_dir, value, default, expected):
    manager = ConfigManager()
    manager.config["custom_int"] = value

    assert manager.get_int("custom_int", default) == expected


@pytest.mark.parametrize(
    ("value", "default", "expected"), [("2.5", 0.0, 2.5), (None, 1.5, 1.5), ("x", 1.5, 1.5)]
)
def test_get_float_falls_back_for_invalid_values(config_dir, value, default, expected):
    manager = ConfigManager()
    manager.config["custom_float"] = value

    assert manager.get_float("custom_float", default) == expected


def test_get_choice_rejects_values_outside_the_schema(config_dir):
    manager = ConfigManager()
    manager.config["theme_mode"] = "dark"
    assert manager.get_choice("theme_mode", "system") == "dark"

    manager.config["theme_mode"] = "neon"
    assert manager.get_choice("theme_mode", "system") == "system"

    assert manager.get_choice("unknown_setting", "fallback") == "fallback"


@pytest.mark.parametrize(("value", "expected"), [(0, 1), (3, 3), (99, 5)])
def test_set_clamps_bounded_int_settings(config_dir, value, expected):
    manager = ConfigManager()

    manager.set("live_multi_pv", value)

    assert manager.get("live_multi_pv") == expected


def test_invalid_bool_setting_keeps_the_previous_value(config_dir):
    manager = ConfigManager()
    assert manager.get("use_cache") is True

    manager.set("use_cache", "not-a-bool")

    assert manager.get("use_cache") is True


def test_new_config_defaults_to_light_preset(config_dir):
    manager = ConfigManager()

    assert manager.analysis_preset == "light"
    assert manager.engine_threads == 1
    assert manager.engine_hash == 128
    assert manager.analysis_depth == 16


def test_existing_custom_values_stay_custom_during_migration(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {
            "analysis_depth": 23,
            "time_per_move": 4.0,
            "multi_pv": 5,
            "engine_threads": 3,
            "engine_hash": 512,
            "live_analysis_time": 3.0,
            "live_multi_pv": 5,
        },
    )

    manager = ConfigManager()

    assert manager.analysis_preset == "custom"
    assert manager.analysis_depth == 23
    assert manager.time_per_move == 4.0
    assert manager.multi_pv == 5
    assert manager.engine_threads == 3


def test_existing_matching_values_select_light_preset(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {
            "engine_threads": 1,
            "engine_hash": 128,
            "analysis_depth": 16,
            "time_per_move": 1.0,
            "multi_pv": 2,
            "live_analysis_time": 0.5,
            "live_multi_pv": 2,
        },
    )

    manager = ConfigManager()

    assert manager.analysis_preset == "light"
    assert manager.engine_threads == 1
    assert manager.multi_pv == 2


def test_set_many_coerces_and_saves_once(config_dir, monkeypatch):
    manager = ConfigManager()
    saves = []
    monkeypatch.setattr(manager, "save_config", lambda: saves.append(True))

    manager.set_many(
        {
            "engine_threads": 2,
            "engine_hash": 256,
            "analysis_depth": 20,
            "time_per_move": 2.0,
            "multi_pv": 3,
            "live_analysis_time": 1.0,
            "live_multi_pv": 3,
            "analysis_preset": "balanced",
        }
    )

    assert saves == [True]
    assert manager.engine_threads == 2
    assert manager.analysis_preset == "balanced"


def test_stored_preset_downgrades_to_custom_when_values_differ(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {
            "analysis_preset": "light",
            "engine_threads": 1,
            "engine_hash": 128,
            "analysis_depth": 18,
            "time_per_move": 1.0,
            "multi_pv": 2,
            "live_analysis_time": 0.5,
            "live_multi_pv": 2,
        },
    )

    manager = ConfigManager()

    assert manager.analysis_preset == "custom"
    assert manager.analysis_depth == 18


def test_legacy_tour_seen_pages_migrate_to_versioned_state(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {"tour_seen_pages": {"0": True, "2": True, "metrics_drill_down": True}},
    )

    manager = ConfigManager()

    tours = manager.tours
    assert tours["schema"] == 1
    assert tours["completed"] == {
        "page.analyze": 1,
        "page.history": 1,
        "page.metrics_drilldown": 1,
    }
    assert tours["dismissed"] == {}
    assert manager.tour_seen_pages == {
        "0": True,
        "2": True,
        "metrics_drill_down": True,
    }
    saved = _saved_config(config_file)
    assert saved["tour_seen_pages"] == {
        "0": True,
        "2": True,
        "metrics_drill_down": True,
    }


def test_existing_tour_state_is_normalized_and_unknown_keys_survive(config_dir):
    config_file = config_dir / "config.json"
    _write_config(
        config_file,
        {
            "tours": {
                "schema": 1,
                "completed": {"page.history": 2, "future.tour": 3},
                "future_key": "keep-me",
            }
        },
    )

    manager = ConfigManager()

    tours = manager.tours
    assert tours["dismissed"] == {}
    assert tours["completed"]["future.tour"] == 3
    assert tours["future_key"] == "keep-me"
    assert _saved_config(config_file)["tours"]["future_key"] == "keep-me"


def test_malformed_tour_state_is_replaced(config_dir):
    config_file = config_dir / "config.json"
    _write_config(config_file, {"tours": "broken"})

    manager = ConfigManager()

    assert manager.tours == {"schema": 1, "completed": {}, "dismissed": {}}
    assert _saved_config(config_file)["tours"]["schema"] == 1


def test_missing_tour_state_gets_defaults(config_dir):
    config_file = config_dir / "config.json"
    _write_config(config_file, {"theme_mode": "dark"})

    manager = ConfigManager()

    assert manager.tours == {"schema": 1, "completed": {}, "dismissed": {}}
    assert _saved_config(config_file)["tours"]["schema"] == 1


def test_set_tours_normalizes_and_persists(config_dir):
    config_file = config_dir / "config.json"
    _write_config(config_file, {})

    manager = ConfigManager()
    manager.set_tours({"completed": {"page.history": 4}, "future_key": True})

    assert manager.tours == {
        "schema": 1,
        "completed": {"page.history": 4},
        "dismissed": {},
        "future_key": True,
    }
    assert _saved_config(config_file)["tours"]["completed"] == {"page.history": 4}
