# SPDX-License-Identifier: GPL-3.0-only
"""Batch 3 i18n guardrails: AST literal audit, shared common.* actions, English parity."""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path
from unittest.mock import patch

import chess
import pytest

from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis
from src.backend.updater.update_checker import UpdateInfo
from src.gui.board.promotion_dialog import PromotionDialog
from src.gui.components import LoadingOverlay, ToastManager
from src.gui.dialogs.book_inspector_dialog import BookInspectorPanel
from src.gui.dialogs.build_book_dialog import BuildBookDialog
from src.gui.dialogs.engine_error_dialog import EngineNotFoundPanel
from src.gui.dialogs.feedback_dialog import FeedbackPanel
from src.gui.dialogs.load_game_dialog import LoadGameDialog
from src.gui.dialogs.review_prompt_dialog import ReviewPromptDialog
from src.gui.dialogs.setup_wizard import SetupWizard
from src.gui.dialogs.shortcut_help_dialog import ShortcutHelpPanel
from src.gui.dialogs.update_dialog import UpdateNotificationPanel
from src.gui.import_workspace import GameImportView
from src.gui.share.share_report_dialog import ShareReportDialog
from src.i18n import runtime, tr
from src.i18n.catalog import CATALOG_DIR
from src.utils.config import ConfigManager

ROOT = Path(__file__).resolve().parents[2]
BATCH3_FILES = sorted(
    [
        ROOT / "src" / "gui" / "components" / "dialogs.py",
        ROOT / "src" / "gui" / "components" / "controls" / "star_rating_widget.py",
        ROOT / "src" / "gui" / "board" / "promotion_dialog.py",
        ROOT / "src" / "gui" / "share" / "share_report_dialog.py",
        *(ROOT / "src" / "gui" / "components" / "feedback").glob("*.py"),
        *(ROOT / "src" / "gui" / "dialogs").rglob("*.py"),
        *(ROOT / "src" / "gui" / "import_workspace").glob("*.py"),
    ]
)

_POSITIONAL_TEXT_CALLS = {
    "Label",
    "RichTextLabel",
    "ElidedLabel",
    "Button",
    "StatusBadge",
    "EmptyState",
    "PulsingSkeleton",
    "SelectOption",
    "setText",
    "setToolTip",
    "setPlaceholderText",
    "setAccessibleName",
    "setWindowTitle",
    "add_tab",
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
    "show_empty",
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
_THIRD_ARG_TEXT_CALLS = {
    "confirm_dialog",
    "show_info_dialog",
    "show_error_dialog",
}
_TEXT_KEYWORDS = {
    "title",
    "subtitle",
    "tooltip",
    "description",
    "text",
    "label",
    "placeholder",
    "accessible_name",
    "confirm_label",
    "cancel_label",
    "close_label",
    "action_label",
    "message",
}
_NON_TEXT_LITERALS = {
    "",
    "-",
    "?",
    "—",
    "0 %",
    "gsk_...",
    "llama-3.3-70b-versatile",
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


def _contains_tr_call(node: ast.AST) -> bool:
    return any(
        isinstance(child, ast.Call)
        and isinstance(child.func, ast.Name)
        and child.func.id in ("tr", "trn")
        for child in ast.walk(node)
    )


def _strip_format_placeholders(node: ast.JoinedStr) -> str:
    return "".join(
        v.value
        for v in node.values
        if isinstance(v, ast.Constant) and isinstance(v.value, str)
    )


def _is_untranslated_text(node: ast.AST) -> bool:
    if _contains_tr_call(node):
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        val = node.value
        if val in _NON_TEXT_LITERALS:
            return False
        if (
            val.startswith(("http://", "https://", "#", "<"))
            or val.endswith((".png", "</p>"))
        ):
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


def _scan_dialog_literals(paths: list[Path]) -> tuple[list[str], list[str]]:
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
            # Diagnostic log calls (`logger.info(...)`, etc.) are not UI strings.
            if (
                isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "logger"
            ):
                continue

            name = _call_name(node)
            if name in ("tr", "trn"):
                first = node.args[0] if node.args else None
                if not (
                    isinstance(first, ast.Constant) and isinstance(first.value, str)
                ):
                    dynamic_tr_calls.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
                continue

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
                        literal_offenders.append(
                            f"{rel}:{node.lineno}: {name}(arg[{idx}]={ast.unparse(node.args[idx])})"
                        )

            for kw in node.keywords:
                if kw.arg in _TEXT_KEYWORDS and _is_untranslated_text(kw.value):
                    literal_offenders.append(
                        f"{rel}:{node.lineno}: {name}(..., {kw.arg}={ast.unparse(kw.value)})"
                    )

    return literal_offenders, dynamic_tr_calls


def test_dialog_literal_scanner_catches_raw_strings_and_dynamic_keys(tmp_path: Path):
    sample = tmp_path / "sample_dialog.py"
    sample.write_text(
        "\n".join(
            [
                "Label('Raw dialog header')",
                "Button('Save', tooltip='Save item')",
                "ToastManager.error(self, 'Raw toast message')",
                "tr(f'dialog.{name}.title')",
            ]
        ),
        encoding="utf-8",
    )
    literals, dynamic = _scan_dialog_literals([sample])
    assert len(literals) == 4
    assert len(dynamic) == 1


def test_no_user_facing_literals_remain_in_dialog_wizard_feedback_modules():
    """Every dialog, wizard, feedback, and import workspace file uses tr()/trn()."""
    literals, dynamic = _scan_dialog_literals(BATCH3_FILES)
    assert literals == []
    assert dynamic == []


def test_shared_actions_live_in_common_catalog_without_duplicates(tmp_path: Path):
    """Shared buttons use common.json (`action.*`, `common.loading`), not per-dialog dupes."""
    common = json.loads((CATALOG_DIR / "en" / "common.json").read_text("utf-8"))
    dialogs = json.loads((CATALOG_DIR / "en" / "dialogs.json").read_text("utf-8"))

    for key in (
        "action.back",
        "action.browse",
        "action.cancel",
        "action.close",
        "action.confirm",
        "action.delete",
        "action.done",
        "action.finish",
        "action.got_it",
        "action.next",
        "action.ok",
        "action.report_issue",
        "action.resume",
        "action.skip",
        "action.stop",
        "action.submit",
        "common.loading",
    ):
        assert key in common

    shared_suffixes = {
        ".cancel",
        ".close",
        ".confirm",
        ".done",
        ".ok",
        ".got_it",
        ".back",
        ".next",
        ".finish",
    }
    duplicate_keys = [
        k
        for k in dialogs
        if not k.startswith("wizard.step.")
        and any(k.endswith(suffix) for suffix in shared_suffixes)
    ]
    assert duplicate_keys == []

    # Verify non-English lookup works for shared action labels and LoadingOverlay.
    catalog_copy = tmp_path / "catalog"
    shutil.copytree(CATALOG_DIR, catalog_copy)
    languages = json.loads((catalog_copy / "languages.json").read_text("utf-8"))
    languages["fr"] = {"native": "Français", "status": "preview"}
    (catalog_copy / "languages.json").write_text(
        json.dumps(languages, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    fr_dir = catalog_copy / "fr"
    fr_dir.mkdir(exist_ok=True)
    fr_common = dict(common)
    fr_common["common.loading"] = "Chargement…"
    fr_common["action.cancel"] = "Annuler"
    (fr_dir / "common.json").write_text(
        json.dumps(fr_common, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    runtime.set_catalog_root(catalog_copy)
    runtime.set_language("fr")
    try:
        assert tr("action.cancel") == "Annuler"
        assert tr("common.loading") == "Chargement…"
    finally:
        runtime.set_catalog_root(None)
        runtime.set_language("en")


@pytest.fixture
def isolated_dialog_env(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.utils.config.get_user_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(ConfigManager, "_shared_config", None)
    with patch("src.utils.config.get_user_data_dir", return_value=str(tmp_path)):
        yield tmp_path


def test_dialogs_and_feedback_english_ui_unchanged(
    qapp, qtbot, isolated_dialog_env: Path
):
    """Dialogs, wizard, import workspace, overlay/toast, and promotion render unchanged English."""
    runtime.set_catalog_root(None)
    runtime.set_language("en")

    overlay = LoadingOverlay()
    qtbot.addWidget(overlay)
    overlay.start()
    assert overlay.text_label.text() == "Loading..."
    overlay.stop()

    toast_host = PromotionDialog(chess.WHITE)
    qtbot.addWidget(toast_host)
    assert toast_host.windowTitle() == "Promote pawn to..."

    handle = ToastManager.info(toast_host, "Hello toast")
    assert handle._toast is not None
    qtbot.addWidget(handle._toast)
    assert handle._toast.accessibleName() == "Info notification: Hello toast"
    handle.dismiss(immediate=True)

    engine_panel = EngineNotFoundPanel()
    qtbot.addWidget(engine_panel)
    assert engine_panel._auto_btn.text() == "Auto-detect Stockfish"
    assert engine_panel._download_btn.text() == "Download Stockfish"
    assert engine_panel._browse_btn.text() == "Browse for Stockfish..."

    review_dialog = ReviewPromptDialog()
    qtbot.addWidget(review_dialog)
    assert review_dialog.windowTitle() == "Rate Chess Analyzer Pro"
    assert review_dialog.btn_submit.text() == "Submit Review"

    feedback_panel = FeedbackPanel()
    qtbot.addWidget(feedback_panel)
    assert feedback_panel.btn_toggle_log.text() == "Preview Log"

    update_panel = UpdateNotificationPanel(
        UpdateInfo(
            available=True,
            current="2.7.0",
            latest="2.8.0",
            html_url="https://example.com",
        )
    )
    qtbot.addWidget(update_panel)
    assert update_panel._btn_download.text() == "Download Update"

    inspector_panel = BookInspectorPanel(
        "Sample Book", str(isolated_dialog_env / "missing.bin")
    )
    qtbot.addWidget(inspector_panel)
    assert inspector_panel.scan_btn.text() == "Scan full book"

    build_dialog = BuildBookDialog()
    qtbot.addWidget(build_dialog)
    assert build_dialog.windowTitle() == "Build Polyglot Book"
    assert build_dialog.build_btn.text() == "Build Book"

    shortcuts_panel = ShortcutHelpPanel()
    qtbot.addWidget(shortcuts_panel)

    share_dialog = ShareReportDialog(
        GameAnalysis(
            game_id="test-id",
            metadata=GameMetadata(white="Alice", black="Bob", result="1-0"),
            moves=[
                MoveAnalysis(
                    move_number=1,
                    ply=0,
                    san="e4",
                    uci="e2e4",
                    fen_before=chess.Board().fen(),
                    classification="Best",
                    eval_after_cp=25,
                )
            ],
            summary={
                "white": {"accuracy": 95.0, "acpl": 12.5, "Best": 1},
                "black": {"accuracy": 87.2, "acpl": 34},
            },
        )
    )
    qtbot.addWidget(share_dialog)
    assert share_dialog.windowTitle() == "Share Game Report"

    load_dialog = LoadGameDialog()
    qtbot.addWidget(load_dialog)
    assert load_dialog.windowTitle() == "Load Game"

    import_view = GameImportView()
    qtbot.addWidget(import_view)
    assert import_view.header.badge_count.text() == "0 games"
    assert import_view.header.badge_saved.text() == "0 in history"

    wizard = SetupWizard(ConfigManager())
    qtbot.addWidget(wizard)
    assert wizard.windowTitle() == "Chess Analyzer Pro - Quick Setup"
    assert wizard.nav_bar.back_btn.text() == "Back"
    assert wizard.nav_bar.next_btn.text() == "Next"
