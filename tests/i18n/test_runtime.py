# SPDX-License-Identifier: GPL-3.0-only
"""Key-based catalog runtime and fallback behaviour."""

from __future__ import annotations

import json

import pytest

from src.i18n import catalog as catalog_module
from src.i18n import runtime


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def catalogs(tmp_path):
    _write(
        tmp_path / "languages.json",
        {
            "en": {"native": "English", "status": "source"},
            "xx": {"native": "Testish", "status": "preview"},
        },
    )
    _write(
        tmp_path / "en" / "common.json",
        {
            "common.cancel": "Cancel",
            "common.hello": "Hello, {name}!",
            "common.count": {"one": "{n} item", "other": "{n} items"},
            "common.only_english": "English only",
        },
    )
    _write(
        tmp_path / "xx" / "common.json",
        {
            "common.cancel": "Anular",
            "common.hello": "Hola, {name}!",
            "common.count": {"one": "{n} elemento", "other": "{n} elementos"},
        },
    )
    _write(tmp_path / "xx" / "context.json", {"common.cancel": "Software action"})
    runtime.set_catalog_root(tmp_path)
    runtime.set_language("en")
    yield tmp_path
    runtime.reset()


def test_translates_active_catalog(catalogs):
    assert runtime.tr("common.cancel") == "Cancel"
    runtime.set_language("xx")
    assert runtime.tr("common.cancel") == "Anular"


def test_interpolates_named_placeholders(catalogs):
    runtime.set_language("xx")
    assert runtime.tr("common.hello", name="Ada") == "Hola, Ada!"


def test_missing_key_falls_back_to_english_per_key(catalogs):
    runtime.set_language("xx")
    assert runtime.tr("common.only_english") == "English only"


def test_unknown_key_returns_the_key(catalogs):
    assert runtime.tr("common.not_a_real_key") == "common.not_a_real_key"


def test_missing_parameter_does_not_raise(catalogs):
    assert runtime.tr("common.hello") == "Hello, {name}!"


def test_plural_categories_follow_the_language(catalogs):
    assert runtime.trn("common.count", 1) == "1 item"
    assert runtime.trn("common.count", 3) == "3 items"
    runtime.set_language("xx")
    assert runtime.trn("common.count", 1) == "1 elemento"
    assert runtime.trn("common.count", 3) == "3 elementos"


def test_missing_language_catalog_falls_back_to_english(catalogs):
    assert runtime.set_language("zz") == "en"
    assert runtime.current_language() == "en"
    assert runtime.tr("common.cancel") == "Cancel"


def test_context_file_is_not_a_message_catalog(catalogs):
    catalog = catalog_module.load_language_catalog("xx", catalogs)
    assert "common.cancel" in catalog
    assert "Software action" not in catalog.values()


def test_duplicate_keys_fail_strict_loading(tmp_path):
    _write(tmp_path / "en" / "a.json", {"common.dupe": "One"})
    _write(tmp_path / "en" / "b.json", {"common.dupe": "Two"})
    with pytest.raises(catalog_module.CatalogError):
        catalog_module.load_language_catalog("en", tmp_path, strict=True)


def test_initialize_activates_the_configured_language(tmp_path, monkeypatch):
    _write(
        tmp_path / "languages.json",
        {
            "en": {"native": "English", "status": "source"},
            "fr": {"native": "Français", "status": "supported"},
        },
    )
    _write(tmp_path / "en" / "common.json", {"common.cancel": "Cancel"})
    _write(tmp_path / "fr" / "common.json", {"common.cancel": "Annuler"})
    runtime.set_catalog_root(tmp_path)
    monkeypatch.setattr(
        "src.utils.config.ConfigManager",
        lambda: type("Cfg", (), {"app_language": "fr"})(),
    )
    try:
        assert runtime.initialize() == "fr"
        assert runtime.current_language() == "fr"
        assert runtime.tr("common.cancel") == "Annuler"
    finally:
        runtime.reset()


def test_missing_plural_category_is_rejected_as_a_value():
    with pytest.raises(catalog_module.CatalogError):
        catalog_module.validate_value_shape("k", {"one": "only"})


def test_llm_language_follows_the_active_ui_language(monkeypatch):
    """A French OS must not make LLM prose French when the UI language is English."""
    runtime.set_catalog_root(None)
    runtime.set_language("en")
    monkeypatch.setenv("LANG", "fr_FR.UTF-8")
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")

    try:
        from src.backend.services.groq_service import (
            _detect_ui_language,
            _detect_ui_locale_code,
        )

        assert _detect_ui_locale_code() == "en"
        assert _detect_ui_language() == "English"
    finally:
        runtime.reset()


def test_llm_language_and_section_labels_use_catalog(tmp_path):
    """Any language in languages.json resolves its name and section labels from the catalog."""
    _write(
        tmp_path / "languages.json",
        {
            "en": {"native": "English", "english": "English", "status": "source"},
            "hi": {"native": "हिन्दी", "english": "Hindi", "status": "preview"},
            "de": {"native": "Deutsch", "english": "German", "status": "preview"},
        },
    )
    _write(
        tmp_path / "en" / "coach.json",
        {
            "coach.summary.section_game_comment": "Game Comment",
            "coach.summary.section_summary": "Summary",
        },
    )
    _write(
        tmp_path / "hi" / "coach.json",
        {
            "coach.summary.section_game_comment": "खेल टिप्पणी",
            "coach.summary.section_summary": "सारांश",
        },
    )
    _write(tmp_path / "de" / "coach.json", {"coach.marker": "Ja"})

    try:
        from src.backend.services.groq_service import GroqService, _detect_ui_language

        runtime.set_catalog_root(tmp_path)
        runtime.set_language("hi")
        assert _detect_ui_language() == "Hindi"
        assert GroqService._section_labels() == {
            "game_comment": "खेल टिप्पणी",
            "summary": "सारांश",
        }

        runtime.set_language("de")
        assert _detect_ui_language() == "German"
        assert GroqService._section_labels() == {
            "game_comment": "Spielkommentar",
            "summary": "Zusammenfassung",
        }
    finally:
        runtime.set_catalog_root(None)
        runtime.set_language("en")
