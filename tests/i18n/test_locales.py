# SPDX-License-Identifier: GPL-3.0-only
"""Locale detection, language registry, and deterministic resolution."""

from __future__ import annotations

import json

from src.i18n import locales


def _registry(tmp_path, data):
    (tmp_path / "languages.json").write_text(json.dumps(data), encoding="utf-8")
    return tmp_path


def test_available_languages_excludes_preview_by_default(tmp_path):
    root = _registry(
        tmp_path,
        {
            "en": {"native": "English", "status": "source"},
            "fr": {"native": "Français", "status": "supported"},
            "de": {"native": "Deutsch", "status": "preview"},
        },
    )
    assert locales.available_languages(root) == [("en", "English"), ("fr", "Français")]
    assert ("de", "Deutsch") in locales.available_languages(root, include_preview=True)


def test_resolve_honours_explicit_setting_then_system_then_english(tmp_path):
    root = _registry(
        tmp_path,
        {
            "en": {"native": "English", "status": "source"},
            "fr": {"native": "Français", "status": "supported"},
            "de": {"native": "Deutsch", "status": "preview"},
        },
    )
    assert locales.resolve_language("fr", "en", root=root) == "fr"
    # Explicit preview is honoured for local testing.
    assert locales.resolve_language("de", "en", root=root) == "de"
    # System only auto-selects enabled languages.
    assert locales.resolve_language("system", "de", root=root) == "en"
    assert locales.resolve_language("system", "fr", root=root) == "fr"
    assert locales.resolve_language("bogus", "xx", root=root) == "en"


def test_system_language_code_reads_locale_environment(monkeypatch):
    monkeypatch.setenv("LC_ALL", "fr_FR.UTF-8")
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    monkeypatch.delenv("LANG", raising=False)
    monkeypatch.delenv("LANGUAGE", raising=False)
    assert locales.system_language_code() == "fr"


def test_locale_values_are_normalised_to_language_codes():
    assert locales._normalise_locale("fr_FR.UTF-8") == "fr"
    assert locales._normalise_locale("en-US") == "en"
    assert locales._normalise_locale("C") == ""
    assert locales._normalise_locale("") == ""


def test_plural_rules_for_shipped_languages():
    from src.i18n.plurals import plural_category

    assert plural_category("en", 1) == "one"
    assert plural_category("en", 2) == "other"
    assert plural_category("fr", 0) == "one"
    assert plural_category("fr", 1) == "one"
    assert plural_category("fr", 2) == "other"
    assert plural_category("pt", 0) == "one"
    assert plural_category("pt", 2) == "other"
