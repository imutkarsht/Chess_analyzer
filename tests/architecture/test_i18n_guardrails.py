# SPDX-License-Identifier: GPL-3.0-only
"""Architecture guardrails: no hardcoded UI text, no dynamic tr() keys, complete catalogs."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from scripts.i18n_catalog import check_catalog

ROOT = Path(__file__).resolve().parents[2]
_SKIP_DIR_PARTS = {
    ("src", "i18n"),
    ("src", "gui", "theme", "bundles"),
    ("src", "gui", "theme", "tokens"),
    ("src", "gui", "theme", "motion"),
    ("src", "gui", "icons"),
    ("src", "gui", "styles"),
}
# SettingsSchema keys are statically validated in tests/i18n/test_settings_i18n.py;
# settings builders resolve those immutable key attributes directly.
_ALLOWED_SCHEMA_SETTINGS_FILES = {
    "src/gui/views/settings_view.py",
    Path("src", "gui", "views", "settings", "components").as_posix() + ".py",
}
_ALLOWED_SCHEMA_ATTRS = {
    "spec.label",
    "spec.description",
    "choice.label",
    "c.label",
}

_POSITIONAL_TEXT_CALLS = {
    "Label",
    "RichTextLabel",
    "ElidedLabel",
    "Button",
    "Checkbox",
    "EmptyState",
    "PulsingSkeleton",
    "SelectOption",
    "setText",
    "setToolTip",
    "setPlaceholderText",
    "setAccessibleName",
    "setAccessibleDescription",
    "setWindowTitle",
    "add_tab",
    "addAction",
    "setTitle",
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "show_empty",
    "set_empty_text",
    "getOpenFileName",
    "getSaveFileName",
    "success",
    "warning",
    "error",
    "info",
    "loading",
    "pause",
}
_SECOND_ARG_TEXT_CALLS = {
    "add_tab",
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "getOpenFileName",
    "getSaveFileName",
    "success",
    "warning",
    "error",
    "info",
    "loading",
}
_THIRD_ARG_TEXT_CALLS = {"confirm_dialog", "show_info_dialog", "show_error_dialog"}
_TEXT_KEYWORDS = {
    "title",
    "subtitle",
    "tooltip",
    "description",
    "placeholder",
    "empty_text",
    "accessible_name",
    "confirm_label",
    "cancel_label",
    "close_label",
    "action_label",
    "message",
}
_TECHNICAL_LITERALS = {
    "",
    "-",
    "?",
    "—",
    "0",
    "0 %",
    "|",
    "│",
    "•",
    "...",
    "…",
    "gsk_...",
    "llama-3.3-70b-versatile",
    "game.pgn",
    "game-report.png",
    "game-analysis",
    "neutral",
    "soft",
    "tonal",
    "quiet",
    "accent",
    "warning",
    "error",
    "info",
    "success",
    "loading",
}
_HAS_WORD = re.compile(r"[A-Za-z]{2,}")


def _call_name(node: ast.Call) -> str:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return ""


def _contains_tr_call(node: ast.AST) -> bool:
    return any(
        isinstance(child, ast.Call)
        and isinstance(child.func, ast.Name)
        and child.func.id in ("tr", "trn")
        for child in ast.walk(node)
    )


def _is_untranslated_text(node: ast.AST) -> bool:
    if _contains_tr_call(node):
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        val = node.value.strip()
        if val in _TECHNICAL_LITERALS:
            return False
        if val.startswith(("http://", "https://", "#", "<")) or val.endswith(
            (".png", "</p>", ".csv", ".pgn")
        ):
            return False
        return bool(_HAS_WORD.search(val))
    if isinstance(node, ast.JoinedStr):
        lit = "".join(
            part.value
            for part in node.values
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
        stripped = re.sub(r"<[^>]+>|&nbsp;", "", lit).strip()
        if not stripped or re.fullmatch(r"[\d\W_v]+", stripped):
            return False
        return bool(_HAS_WORD.search(stripped))
    if isinstance(node, ast.IfExp):
        return _is_untranslated_text(node.body) or _is_untranslated_text(node.orelse)
    return False


def _audit_targets() -> list[Path]:
    targets: list[Path] = []
    for base in (ROOT / "src" / "gui", ROOT / "src" / "config" / "tour"):
        for path in sorted(base.rglob("*.py")):
            parts = path.relative_to(ROOT).parts
            if any(parts[: len(skip)] == skip for skip in _SKIP_DIR_PARTS):
                continue
            targets.append(path)
    return targets


def _scan_literals(paths: list[Path]) -> list[str]:
    offenders: list[str] = []
    for path in paths:
        rel = (
            path.relative_to(ROOT).as_posix()
            if path.is_relative_to(ROOT)
            else path.name
        )
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "logger"
            ):
                continue
            name = _call_name(node)
            if name in _POSITIONAL_TEXT_CALLS:
                indices = (
                    [1]
                    if name in _SECOND_ARG_TEXT_CALLS
                    else ([0] if node.args else [])
                )
                if name in _THIRD_ARG_TEXT_CALLS:
                    indices.append(2)
                for idx in indices:
                    if idx < len(node.args) and _is_untranslated_text(node.args[idx]):
                        offenders.append(
                            f"{rel}:{node.lineno}: {name}(arg[{idx}]={ast.unparse(node.args[idx])})"
                        )
            for kw in node.keywords:
                if kw.arg in _TEXT_KEYWORDS and _is_untranslated_text(kw.value):
                    offenders.append(
                        f"{rel}:{node.lineno}: {name}(..., {kw.arg}={ast.unparse(kw.value)})"
                    )
    return offenders


def _scan_dynamic_tr_calls(paths: list[Path]) -> list[str]:
    dynamic: list[str] = []
    for path in paths:
        rel = (
            path.relative_to(ROOT).as_posix()
            if path.is_relative_to(ROOT)
            else path.name
        )
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name not in ("tr", "trn"):
                continue
            first = node.args[0] if node.args else None
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                continue
            expr = ast.unparse(first) if first is not None else ""
            if rel in _ALLOWED_SCHEMA_SETTINGS_FILES and expr in _ALLOWED_SCHEMA_ATTRS:
                continue
            dynamic.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
    return dynamic


def test_no_untranslated_ui_literals_outside_catalog(tmp_path: Path):
    """UI setters and widget constructors must resolve copy through tr()/trn()."""
    sample = tmp_path / "sample_ui.py"
    sample.write_text(
        "\n".join(
            [
                "widget.setText('Raw label')",
                "widget.setToolTip('Raw tooltip')",
                "widget.setWindowTitle('Raw title')",
                "widget.setPlaceholderText('Raw hint')",
                "widget.setAccessibleName('Raw name')",
            ]
        ),
        encoding="utf-8",
    )
    assert len(_scan_literals([sample])) == 5
    assert _scan_literals(_audit_targets()) == []


def test_no_dynamic_tr_keys_anywhere(tmp_path: Path):
    """Translation keys must stay static literals so tooling and audits remain complete."""
    sample = tmp_path / "sample_dynamic.py"
    sample.write_text("tr(f'nav.{slug}')\n", encoding="utf-8")
    assert len(_scan_dynamic_tr_calls([sample])) == 1

    all_src = sorted((ROOT / "src").rglob("*.py"))
    assert _scan_dynamic_tr_calls(all_src) == []


def test_catalog_parity_and_setting_specs_pass_strict_check():
    """English catalog, SettingSpecs, duplicates, sorting, and supported packs pass."""
    assert check_catalog(strict=True) == 0
