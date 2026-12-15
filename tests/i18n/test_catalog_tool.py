# SPDX-License-Identifier: GPL-3.0-only
"""Catalog maintenance tool: parity, placeholders, sorting, scaffolding."""

from __future__ import annotations

import json

from scripts import i18n_catalog as tool
from src.i18n import available_languages, runtime


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _catalog(root, *, fr_status="preview", fr_value="Hello"):
    _write(
        root / "languages.json",
        {
            "en": {"native": "English", "status": "source"},
            "fr": {"native": "Français", "status": fr_status},
        },
    )
    _write(root / "en" / "common.json", {"common.hello": "Hello, {name}!"})
    _write(root / "fr" / "common.json", {"common.hello": fr_value})


def test_check_passes_complete_catalogs(tmp_path, capsys):
    _catalog(tmp_path, fr_status="supported", fr_value="Bonjour, {name}!")
    assert tool.check_catalog(tmp_path) == 0
    assert "OK:" in capsys.readouterr().out


def test_supported_language_with_missing_keys_fails(tmp_path, capsys):
    _catalog(tmp_path, fr_status="supported", fr_value="Bonjour")
    _write(
        tmp_path / "fr" / "common.json",
        {"common.hello": "Bonjour, {name}!"},
    )
    _write(tmp_path / "en" / "navigation.json", {"nav.analysis": "Analysis"})
    assert tool.check_catalog(tmp_path) == 1
    assert "missing keys" in capsys.readouterr().err


def test_preview_language_with_missing_keys_only_warns(tmp_path, capsys):
    _catalog(tmp_path, fr_status="preview", fr_value="Bonjour, {name}!")
    _write(tmp_path / "en" / "navigation.json", {"nav.analysis": "Analysis"})
    assert tool.check_catalog(tmp_path) == 0
    assert "warning:" in capsys.readouterr().err


def test_placeholder_mismatch_fails(tmp_path, capsys):
    _catalog(tmp_path, fr_status="supported", fr_value="Bonjour")
    assert tool.check_catalog(tmp_path) == 1
    assert "placeholders" in capsys.readouterr().err


def test_unsorted_catalog_fails_and_sort_fixes_it(tmp_path):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    _write(
        tmp_path / "en" / "common.json",
        {"common.z": "Z", "common.a": "A"},
    )
    assert tool.check_catalog(tmp_path) == 1

    assert tool.sort_catalog(tmp_path) == 0

    assert tool.check_catalog(tmp_path) == 0
    ordered = list(
        json.loads((tmp_path / "en" / "common.json").read_text()).keys()
    )
    assert ordered == ["common.a", "common.z"]


def test_add_key_scaffolds_a_namespace(tmp_path, capsys):
    assert tool.add_key("stats.example.title", "Example", tmp_path) == 0
    data = json.loads((tmp_path / "en" / "stats.json").read_text())
    assert data == {"stats.example.title": "Example"}
    assert "Added" in capsys.readouterr().out


def test_find_searches_keys_and_values(tmp_path):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    _write(tmp_path / "en" / "common.json", {"common.hello": "Hello there"})
    assert tool.find_in_catalogs("hello", tmp_path) == 0
    assert tool.find_in_catalogs("missing-term", tmp_path) == 1


def test_sync_settings_scaffolds_missing_keys_in_temp_catalog(tmp_path, capsys):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    _write(tmp_path / "en" / "settings.json", {})

    assert tool.sync_settings(tmp_path) == 0
    out = capsys.readouterr().out
    assert "added" in out and "0 key(s) added" not in out

    scaffolded = json.loads((tmp_path / "en" / "settings.json").read_text())
    assert "settings.analysis_depth.label" in scaffolded
    assert "settings.theme_mode.choice.dark" in scaffolded

    assert tool.sync_settings(tmp_path) == 0
    assert "sync-settings: 0 key(s) added" in capsys.readouterr().out


def test_sync_settings_reports_zero_missing_on_repo_catalog(capsys):
    assert tool.sync_settings() == 0
    assert "sync-settings: 0 key(s) added" in capsys.readouterr().out


def test_referenced_key_missing_from_english_fails_check(tmp_path, capsys):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    _write(tmp_path / "en" / "common.json", {"common.ok": "OK"})
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "widget.py").write_text("x = tr('common.missing_key')\n", encoding="utf-8")

    assert tool.check_catalog(tmp_path, source_root=src_dir) == 1
    assert "missing from catalog" in capsys.readouterr().err


def test_strict_check_fails_on_unused_english_key(tmp_path, capsys):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    _write(tmp_path / "en" / "common.json", {"common.ok": "OK", "common.unused": "Stale"})
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    (src_dir / "widget.py").write_text("x = tr('common.ok')\n", encoding="utf-8")

    assert tool.check_catalog(tmp_path, source_root=src_dir, strict=False) == 0
    assert "warning:" in capsys.readouterr().err
    assert tool.check_catalog(tmp_path, source_root=src_dir, strict=True) == 1
    assert "error:" in capsys.readouterr().err


def test_duplicate_keys_within_and_across_files_fail_check(tmp_path, capsys):
    _write(tmp_path / "languages.json", {"en": {"native": "English", "status": "source"}})
    (tmp_path / "en").mkdir()
    (tmp_path / "en" / "common.json").write_text(
        '{"common.dup": "First", "common.dup": "Second"}\n',
        encoding="utf-8",
    )
    assert tool.check_catalog(tmp_path) == 1
    assert "Duplicate key" in capsys.readouterr().err

    _write(tmp_path / "en" / "common.json", {"common.shared": "First"})
    _write(tmp_path / "en" / "navigation.json", {"common.shared": "Second"})
    assert tool.check_catalog(tmp_path) == 1
    assert "Duplicate key" in capsys.readouterr().err


def test_drop_in_language_pack_works_without_code_changes(tmp_path):
    _catalog(tmp_path, fr_status="supported", fr_value="Bonjour, {name}!")
    langs = json.loads((tmp_path / "languages.json").read_text(encoding="utf-8"))
    langs["es"] = {"native": "Español", "status": "supported"}
    _write(tmp_path / "languages.json", langs)
    _write(tmp_path / "es" / "common.json", {"common.hello": "Hola, {name}!"})

    assert tool.check_catalog(tmp_path, strict=True) == 0
    try:
        runtime.set_catalog_root(tmp_path)
        assert ("es", "Español") in available_languages(tmp_path)
        assert runtime.set_language("es") == "es"
        assert runtime.tr("common.hello", name="Ada") == "Hola, Ada!"
    finally:
        runtime.reset()
