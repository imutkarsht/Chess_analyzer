# SPDX-License-Identifier: GPL-3.0-only
"""Settings i18n guardrails: schema keys, AST literal audit, search, and English parity."""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path
from unittest.mock import patch

import pytest

from src.config.analysis_presets import spec_items
from src.config.settings_schema import SETTINGS
from src.gui.views.settings_view import SettingsView
from src.i18n import runtime
from src.i18n.catalog import CATALOG_DIR

ROOT = Path(__file__).resolve().parents[2]
SETTINGS_FILES = sorted(
    [
        ROOT / "src" / "config" / "analysis_presets.py",
        ROOT / "src" / "gui" / "views" / "settings_view.py",
        *(ROOT / "src" / "gui" / "views" / "settings").glob("*.py"),
    ]
)

_POSITIONAL_TEXT_CALLS = {
    "Label",
    "Button",
    "InfoButton",
    "SelectOption",
    "QListWidgetItem",
    "setText",
    "setToolTip",
    "setPlaceholderText",
    "setAccessibleName",
    "add_tab",
    "add_row",
    "set_link",
    "_toast",
    "_warn",
    "_section_title",
    "_add_section",
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "getExistingDirectory",
    "getOpenFileName",
    "getSaveFileName",
    "getText",
    "success",
    "warning",
    "error",
    "info",
    "loading",
}
_SECOND_ARG_TEXT_CALLS = {
    "set_link",
    "_toast",
    "success",
    "warning",
    "error",
    "info",
    "loading",
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "getExistingDirectory",
    "getOpenFileName",
    "getSaveFileName",
    "getText",
}
_THIRD_ARG_TEXT_CALLS = {
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "getText",
}
_TEXT_KEYWORDS = {
    "title",
    "subtitle",
    "tooltip",
    "description",
    "text",
    "label",
    "hint",
    "accessible_name",
    "confirm_label",
    "loading_message",
    "placeholder",
}
_NON_TEXT_LITERALS = {"", "-"}
_HAS_WORD = re.compile(r"[A-Za-z]{2,}")
# Intentional schema-driven calls where the first arg to tr() is an attribute/variable.
_ALLOWED_DYNAMIC_TR_STEMS = {"components", "settings_view"}


def _contains_tr_call(node: ast.AST) -> bool:
    return any(
        isinstance(child, ast.Call)
        and isinstance(child.func, ast.Name)
        and child.func.id in ("tr", "trn")
        for child in ast.walk(node)
    )


def _strip_format_placeholders(node: ast.JoinedStr) -> str:
    parts = [
        v.value
        for v in node.values
        if isinstance(v, ast.Constant) and isinstance(v.value, str)
    ]
    return "".join(parts)


def _is_untranslated_text(node: ast.AST) -> bool:
    if _contains_tr_call(node):
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        val = node.value
        if val in _NON_TEXT_LITERALS:
            return False
        # Technical URLs or file patterns are not UI prose.
        if val.startswith(("http://", "https://")) or val.endswith(".wav"):
            return False
        return bool(_HAS_WORD.search(val))
    if isinstance(node, ast.JoinedStr):
        return bool(_HAS_WORD.search(_strip_format_placeholders(node)))
    if isinstance(node, ast.IfExp):
        return _is_untranslated_text(node.body) or _is_untranslated_text(node.orelse)
    return False


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _scan_settings_literals(paths: list[Path]) -> tuple[list[str], list[str]]:
    literal_offenders: list[str] = []
    dynamic_tr_calls: list[str] = []

    for path in paths:
        rel = (
            path.relative_to(ROOT).as_posix()
            if path.is_relative_to(ROOT)
            else path.name
        )
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)

            if name in ("tr", "trn"):
                first = node.args[0] if node.args else None
                is_literal = isinstance(first, ast.Constant) and isinstance(
                    first.value, str
                )
                is_allowed_dynamic = (
                    path.stem in _ALLOWED_DYNAMIC_TR_STEMS
                    and isinstance(first, (ast.Attribute, ast.Name))
                )
                if not is_literal and not is_allowed_dynamic:
                    dynamic_tr_calls.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
                continue

            if name in _POSITIONAL_TEXT_CALLS:
                # ToastManager.* and dialog helpers take `self` as arg 0.
                check_indices = []
                if name in _SECOND_ARG_TEXT_CALLS:
                    if name == "set_link":
                        check_indices = [1]
                    elif name == "_toast":
                        check_indices = [0]
                    else:
                        check_indices = [1]
                elif name != "binder" and node.args:
                    check_indices = [0]
                if name in _THIRD_ARG_TEXT_CALLS:
                    check_indices.append(2)

                for idx in check_indices:
                    if idx < len(node.args) and _is_untranslated_text(node.args[idx]):
                        literal_offenders.append(
                            f"{rel}:{node.lineno}: {name}(arg[{idx}]={ast.unparse(node.args[idx])})"
                        )
            elif (
                name == "__init__"
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Call)
                and _call_name(node.func.value) == "super"
                and node.args
                and _is_untranslated_text(node.args[0])
            ):
                literal_offenders.append(
                    f"{rel}:{node.lineno}: super().__init__({ast.unparse(node.args[0])})"
                )
            elif name == "RadioChoice":
                opts = node.args[0] if node.args else None
                if isinstance(opts, (ast.List, ast.Tuple)):
                    for elt in opts.elts:
                        if (
                            isinstance(elt, ast.Tuple)
                            and len(elt.elts) >= 2
                            and _is_untranslated_text(elt.elts[1])
                        ):
                            literal_offenders.append(
                                f"{rel}:{node.lineno}: RadioChoice label {ast.unparse(elt.elts[1])}"
                            )

            for kw in node.keywords:
                if kw.arg in _TEXT_KEYWORDS and _is_untranslated_text(kw.value):
                    literal_offenders.append(
                        f"{rel}:{node.lineno}: {name}(..., {kw.arg}={ast.unparse(kw.value)})"
                    )

    return literal_offenders, dynamic_tr_calls


def test_setting_specs_carry_catalog_keys_and_english_entries_exist():
    """Every SettingSpec holds i18n keys (not English prose) and visible keys exist."""
    en_settings = json.loads(
        (CATALOG_DIR / "en" / "settings.json").read_text(encoding="utf-8")
    )
    assert len(SETTINGS) >= 69
    for spec in SETTINGS:
        assert spec.label == f"settings.{spec.key}.label"
        assert spec.description == f"settings.{spec.key}.description"
        for choice in spec.choices:
            assert choice.label.startswith(f"settings.{spec.key}.choice.")

    for spec in SETTINGS:
        if not spec.ui or spec.tier == "internal":
            continue
        assert spec.label in en_settings
        assert spec.description in en_settings
        for choice in spec.choices:
            assert choice.label in en_settings


def test_settings_literal_scanner_catches_raw_strings_and_dynamic_keys(tmp_path: Path):
    sample = tmp_path / "sample_settings_card.py"
    sample.write_text(
        "\n".join(
            [
                "super().__init__('Raw Group Title', parent)",
                "Label('Raw text', parent=self)",
                "Button('Click me', tooltip='Raw tip', parent=self)",
                "tr(f'settings.{name}.label')",
            ]
        ),
        encoding="utf-8",
    )
    literals, dynamic = _scan_settings_literals([sample])
    assert len(literals) == 4
    assert len(dynamic) == 1


def test_no_user_facing_literals_remain_in_settings_modules():
    """Every Settings card module and SettingsView uses tr()/trn() for UI strings."""
    literals, dynamic = _scan_settings_literals(SETTINGS_FILES)
    assert literals == []
    assert dynamic == []


@pytest.fixture
def isolated_settings_env(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.utils.config.get_user_data_dir", lambda: str(tmp_path))
    monkeypatch.delenv("LICHESS_TOKEN", raising=False)
    with patch("src.utils.config.get_user_data_dir", return_value=str(tmp_path)):
        yield tmp_path


def test_settings_search_matches_translated_locale(
    qapp, qtbot, isolated_settings_env: Path
):
    """Settings search indexes translated category/spec labels in the active locale."""
    catalog_copy = isolated_settings_env / "catalog"
    shutil.copytree(CATALOG_DIR, catalog_copy)

    languages = json.loads((catalog_copy / "languages.json").read_text("utf-8"))
    languages["fr"] = {"native": "Français", "status": "preview"}
    (catalog_copy / "languages.json").write_text(
        json.dumps(languages, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    fr_dir = catalog_copy / "fr"
    fr_dir.mkdir(exist_ok=True)
    fr_settings = json.loads(
        (catalog_copy / "en" / "settings.json").read_text("utf-8")
    )
    fr_settings["settings.category.analysis"] = "Analysefr"
    fr_settings["settings.category.appearance"] = "Apparencefr"
    fr_settings["settings.analysis_depth.label"] = "ProfondeurUniqueXYZ"
    fr_settings["settings.search.analysis"] = "motcleanalyse"
    (fr_dir / "settings.json").write_text(
        json.dumps(fr_settings, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    runtime.set_catalog_root(catalog_copy)
    runtime.set_language("fr")
    try:
        view = SettingsView()
        qtbot.addWidget(view)

        categories = [
            view.category_list.item(i).text() for i in range(view.category_list.count())
        ]
        assert categories[0] == "Analysefr"
        assert categories[1] == "Play & Learn"
        assert categories[2] == "Apparencefr"

        view._filter_categories("profondeuruniquexyz")
        visible = [
            view.category_list.item(i).text()
            for i in range(view.category_list.count())
            if not view.category_list.item(i).isHidden()
        ]
        assert visible == ["Analysefr"]

        view._filter_categories("motcleanalyse")
        visible_extra = [
            view.category_list.item(i).text()
            for i in range(view.category_list.count())
            if not view.category_list.item(i).isHidden()
        ]
        assert visible_extra == ["Analysefr"]
    finally:
        runtime.set_catalog_root(None)
        runtime.set_language("en")


def test_settings_english_ui_strings_unchanged(qapp, qtbot, isolated_settings_env: Path):
    """All Settings categories, cards, and labels render unchanged English UI text."""
    runtime.set_catalog_root(None)
    runtime.set_language("en")
    view = SettingsView()
    qtbot.addWidget(view)

    assert view.header_lbl.text() == "Settings"
    assert view.search_input.placeholderText() == "Search settings..."
    assert view.save_settings_btn.text() == "Save Settings"

    categories = [
        view.category_list.item(i).text() for i in range(view.category_list.count())
    ]
    assert categories == [
        "Analysis",
        "Play & Learn",
        "Appearance",
        "Board & Sound",
        "AI Coach",
        "Integrations",
        "Data & Storage",
        "Keyboard",
        "About & Links",
    ]

    assert view.engine_settings.title() == "Chess Engine"
    assert view.full_analysis_settings.title() == "Full Analysis"
    assert view.live_analysis_settings.title() == "Live Analysis"
    assert view.play_settings.title() == "Play && Learn"
    assert view.book_settings.title() == "Opening Book"
    assert view.display_settings.title() == "Display && Text"
    assert view.theme_accent_settings.title() == "Theme && Accent"
    assert view.board_pieces_settings.title() == "Board && Pieces"
    assert view.window_layout_settings.title() == "Window && Layout"
    assert view.dashboard_layout_settings.title() == "Dashboard Layout"
    assert view.sound_settings.title() == "Sound && Feedback"
    assert view.api_settings.title() == "API Configuration"
    assert view.coach_settings.title() == "Move Explanations"
    assert view.player_settings.chesscom_card.title() == "Chess.com"
    assert view.player_settings.lichess_card.title() == "Lichess"
    assert view.player_settings.import_network_card.title() == "Import & Network"
    assert view.storage_settings.title() == "Storage"
    assert view.retention_settings.title() == "Cache Retention"
    assert view.maintenance_settings.title() == "Maintenance"
    assert view.backup_settings.title() == "Backup && Restore"
    assert view.danger_settings.title() == "Danger Zone"
    assert view.shortcut_settings.title() == "Keyboard Shortcuts"
    assert view.links_settings.title() == "About"
    assert view.tour_settings.title() == "Guided Tours"

    assert dict(spec_items("light", cpu_count=8))["Hash"] == "128 MB"
