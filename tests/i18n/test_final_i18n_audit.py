# SPDX-License-Identifier: GPL-3.0-only
"""Batch 4 final i18n guardrails: app-wide AST audit, catalog parity, and passthrough."""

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
from src.config.tour.registry import resolve_tour_text
from src.gui.analysis.analysis_panel import AnalysisPanel
from src.gui.analysis.coach.card import CoachCardWidget
from src.gui.analysis.coach.summary import SummaryPanel
from src.gui.analysis.moves.cell import MoveCellWidget
from src.gui.analysis.moves.controls import MoveControls
from src.gui.analysis.moves.view import MoveListEntry
from src.gui.board.board_game_header import BoardGameHeader
from src.gui.components import (
    PaginationBar,
    PaginationState,
    Sidebar,
    WelcomePanel,
)
from src.gui.share.report_card import ShareReportRenderer
from src.gui.tour.definitions import TOURS
from src.gui.views.explorer.book_row import BookRowWidget
from src.gui.views.history_batch import BatchSelectionBar
from src.gui.views.history_filter_bar import HistoryFilterBar
from src.gui.views.settings.theme_gallery import ThemeGallery
from src.i18n import runtime
from src.i18n.catalog import CATALOG_DIR, load_language_catalog
from src.utils.config import ConfigManager

ROOT = Path(__file__).resolve().parents[2]
_SKIP_DIR_PARTS = {
    ("src", "i18n"),
    ("src", "gui", "theme", "bundles"),
    ("src", "gui", "theme", "tokens"),
    ("src", "gui", "theme", "motion"),
    ("src", "gui", "icons"),
    ("src", "gui", "styles"),
}
# SettingsSchema keys are statically validated in test_settings_i18n.py; their
# widget builders look up those immutable key attributes directly.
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
            if (
                rel in _ALLOWED_SCHEMA_SETTINGS_FILES
                and expr in _ALLOWED_SCHEMA_ATTRS
            ):
                continue
            dynamic.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
    return dynamic


def test_app_wide_no_user_facing_literals_and_no_dynamic_tr_keys(tmp_path: Path):
    """All GUI and tour modules resolve UI text via static catalog keys."""
    sample = tmp_path / "sample_ui.py"
    sample.write_text(
        "\n".join(
            [
                "Label('Untranslated header')",
                "tr(f'nav.{slug}')",
            ]
        ),
        encoding="utf-8",
    )
    assert len(_scan_literals([sample])) == 1
    assert len(_scan_dynamic_tr_calls([sample])) == 1

    literals = _scan_literals(_audit_targets())
    assert literals == []

    all_src = sorted((ROOT / "src").rglob("*.py"))
    assert _scan_dynamic_tr_calls(all_src) == []


def test_english_catalog_has_all_referenced_keys_and_valid_placeholders():
    """Every static tr()/trn() reference in src/ resolves cleanly in en/."""
    en_catalog = load_language_catalog("en", CATALOG_DIR, strict=True)
    missing: list[str] = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _call_name(node)
            if name not in ("tr", "trn") or not node.args:
                continue
            first = node.args[0]
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and first.value not in en_catalog
            ):
                missing.append(f"{path.relative_to(ROOT)}:{node.lineno} -> {first.value}")
    assert missing == []


@pytest.fixture
def isolated_chrome_env(tmp_path: Path, monkeypatch):
    monkeypatch.setattr("src.utils.config.get_user_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(ConfigManager, "_shared_config", None)
    with patch("src.utils.config.get_user_data_dir", return_value=str(tmp_path)):
        yield tmp_path


def test_remaining_chrome_and_tours_english_unchanged(
    qapp, qtbot, isolated_chrome_env: Path
):
    """Sidebar, Welcome, History controls, Analysis tabs/coach, Pagination, and Tours keep exact English."""
    runtime.set_catalog_root(None)
    runtime.set_language("en")

    cfg = ConfigManager()
    sidebar = Sidebar(cfg)
    qtbot.addWidget(sidebar)
    assert [btn.text() for btn in sidebar._nav_buttons] == [
        "Analyze",
        "Explorer",
        "History",
        "Stats",
        "Settings",
    ]
    assert sidebar.btn_help.text() == "Help (F1)"
    assert sidebar.btn_exit.text() == "Exit"

    welcome = WelcomePanel()
    qtbot.addWidget(welcome)
    assert welcome.title_label.text() == "Chess Analyzer Pro"
    assert welcome.btn_github.text() == "Star on GitHub"

    pstate = PaginationState(page_size=10)
    pstate.set_total_items(25)
    assert pstate.range_text() == "1–10 of 25"
    assert pstate.page_text(include_total=True) == "Page 1 of 3 (25 total)"
    pbar = PaginationBar()
    qtbot.addWidget(pbar)
    assert pbar.prev_btn.text() == "‹ Prev"
    assert pbar.next_btn.text() == "Next ›"

    filter_bar = HistoryFilterBar()
    qtbot.addWidget(filter_bar)
    assert filter_bar.search_input.placeholderText() == "Search player, opening, date..."
    assert filter_bar.btn_filters.text() == "Filters"

    sel_bar = BatchSelectionBar()
    qtbot.addWidget(sel_bar)
    assert sel_bar.count_label.text() == "0 selected"

    analysis_panel = AnalysisPanel()
    qtbot.addWidget(analysis_panel)
    assert [analysis_panel.tabs.tab_text(i) for i in range(4)] == [
        "Evaluation",
        "Report",
        "Coach",
        "Tactics",
    ]

    coach_card = CoachCardWidget()
    qtbot.addWidget(coach_card)
    assert coach_card.btn_best.text() == "Show best move"
    assert coach_card.btn_line.text() == "Play line"

    summary = SummaryPanel()
    qtbot.addWidget(summary)
    assert summary.btn_generate_summary.text() == "Generate AI coach summary"

    controls = MoveControls(variant="analysis")
    qtbot.addWidget(controls)
    assert controls.btn_flip.toolTip() == "Flip board (F)"

    header = BoardGameHeader()
    qtbot.addWidget(header)
    assert header.vs_label.text() == "vs"

    assert TOURS
    for tour in TOURS:
        assert resolve_tour_text(tour.title)
        for step in tour.steps:
            assert resolve_tour_text(step.title)
            assert resolve_tour_text(step.body)


def test_external_data_passthrough_untouched_across_locales(
    qapp, qtbot, isolated_chrome_env: Path
):
    """External player names, PGN/ECO/opening, SAN/UCI moves, and sources pass through unchanged."""
    catalog_copy = isolated_chrome_env / "catalog"
    shutil.copytree(CATALOG_DIR, catalog_copy)

    languages = json.loads((catalog_copy / "languages.json").read_text("utf-8"))
    languages["fr"] = {"native": "Français", "status": "preview"}
    (catalog_copy / "languages.json").write_text(
        json.dumps(languages), encoding="utf-8"
    )

    fr_dir = catalog_copy / "fr"
    shutil.copytree(catalog_copy / "en", fr_dir)
    nav_fr = json.loads((fr_dir / "navigation.json").read_text("utf-8"))
    nav_fr["board.header.matchup"] = "{white} ({white_elo}) contre {black} ({black_elo})"
    nav_fr["explorer.book.play_move"] = "Jouer {san}"
    (fr_dir / "navigation.json").write_text(json.dumps(nav_fr), encoding="utf-8")

    coach_fr = json.loads((fr_dir / "coach.json").read_text("utf-8"))
    coach_fr["share.md.title"] = "# Rapport: {white} contre {black}"
    coach_fr["share.md.opening_line"] = "- **Ouverture :** {value}"
    (fr_dir / "coach.json").write_text(json.dumps(coach_fr), encoding="utf-8")

    common_fr = json.loads((fr_dir / "common.json").read_text("utf-8"))
    common_fr["common.vs"] = "contre"
    (fr_dir / "common.json").write_text(json.dumps(common_fr), encoding="utf-8")

    white_player = "Magnus Ø. Carlsen"
    black_player = "Ян Непомнящий"
    opening_name = "Ruy Lopez: Berlin Defense"
    eco_code = "C65"
    san_move = "Nxf7#"

    try:
        runtime.set_catalog_root(catalog_copy)
        runtime.set_language("fr")

        header = BoardGameHeader()
        qtbot.addWidget(header)
        header.set_info(white_player, 2839, black_player, 2770, "1-0")
        assert header.vs_label.text() == "contre"
        assert header.white_label.text() == f"{white_player} (2839)"
        assert header.black_label.text() == f"{black_player} (2770)"
        assert white_player in header.toolTip() and black_player in header.toolTip()

        game = GameAnalysis(
            game_id="passthrough-id",
            metadata=GameMetadata(
                white=white_player,
                black=black_player,
                white_elo=2839,
                black_elo=2770,
                result="1-0",
                eco=eco_code,
                opening=opening_name,
                source="CustomArchive_UserPack",
            ),
            moves=[
                MoveAnalysis(
                    move_number=12,
                    ply=22,
                    san=san_move,
                    uci="g5f7",
                    fen_before=chess.Board().fen(),
                    classification="Brilliant",
                    eval_after_cp=990,
                )
            ],
            summary={
                "white": {"accuracy": 96.4, "acpl": 9.0, "Brilliant": 1},
                "black": {"accuracy": 81.2, "acpl": 42.0},
            },
        )
        markdown = ShareReportRenderer.markdown_summary(game)
        assert f"{white_player} contre {black_player}" in markdown
        assert f"{eco_code} · {opening_name}" in markdown

        cell = MoveCellWidget()
        qtbot.addWidget(cell)
        cell.set_entry(
            MoveListEntry(san=san_move, classification="Brilliant"),
            move_index=0,
        )
        assert cell._san_label.text() == san_move
        assert san_move in cell.toolTip()

        book_row = BookRowWidget(san_move)
        qtbot.addWidget(book_row)
        assert book_row.toolTip() == f"Jouer {san_move}"

        gallery = ThemeGallery(ConfigManager())
        qtbot.addWidget(gallery)
        assert "dark" in gallery.cards
    finally:
        runtime.set_catalog_root(None)
        runtime.set_language("en")
