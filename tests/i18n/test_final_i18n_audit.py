# SPDX-License-Identifier: GPL-3.0-only
"""English parity and external-data passthrough checks for window chrome and tours."""

from __future__ import annotations

import json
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
from src.i18n.catalog import CATALOG_DIR
from src.utils.config import ConfigManager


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
        "Play & Learn",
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
    shutil.copytree(catalog_copy / "en", fr_dir, dirs_exist_ok=True)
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


def test_termination_tactics_and_report_widgets_localize(
    qapp, qtbot, isolated_chrome_env: Path
):
    """Termination banners, history items, ReportTab gauges, and TacticsTab localize cleanly."""
    from src.backend.analysis.tactics.report import GameTacticEntry, GameTacticsReport
    from src.gui.analysis.tabs.report_tab import ReportTab
    from src.gui.analysis.tabs.tactics_tab import TacticsTab
    from src.gui.components import Label
    from src.gui.components.lists.game_list_item_widget import GameListItemWidget
    from src.gui.utils.result_ui import format_termination_description

    catalog_copy = isolated_chrome_env / "catalog_extra"
    shutil.copytree(CATALOG_DIR, catalog_copy)
    languages = json.loads((catalog_copy / "languages.json").read_text("utf-8"))
    languages["fr"] = {"native": "Français", "english": "French", "status": "preview"}
    (catalog_copy / "languages.json").write_text(json.dumps(languages), encoding="utf-8")

    fr_dir = catalog_copy / "fr"
    shutil.copytree(catalog_copy / "en", fr_dir, dirs_exist_ok=True)
    common_fr = json.loads((fr_dir / "common.json").read_text("utf-8"))
    common_fr["game.termination.resignation.winner"] = "{winner} a gagné par abandon"
    common_fr["game.termination.stalemate"] = "Nulle par pat"
    (fr_dir / "common.json").write_text(json.dumps(common_fr), encoding="utf-8")

    dialogs_fr = json.loads((fr_dir / "dialogs.json").read_text("utf-8"))
    dialogs_fr["dialog.promotion.white"] = "Blancs"
    dialogs_fr["dialog.promotion.black"] = "Noirs"
    (fr_dir / "dialogs.json").write_text(json.dumps(dialogs_fr), encoding="utf-8")

    coach_fr = json.loads((fr_dir / "coach.json").read_text("utf-8"))
    coach_fr["tactics.section.executed"] = "Tactiques réussies"
    coach_fr["tactics.summary.executed"] = "{count} réussie"
    coach_fr["report.acpl_value"] = "ACPL fr {value}"
    coach_fr["report.acpl_empty"] = "ACPL vide"
    (fr_dir / "coach.json").write_text(json.dumps(coach_fr), encoding="utf-8")

    try:
        runtime.set_catalog_root(catalog_copy)
        runtime.set_language("fr")

        assert (
            format_termination_description("resignation", "0-1", "Alice", "Bob")
            == "Bob a gagné par abandon"
        )
        assert format_termination_description("stalemate", "1/2-1/2") == "Nulle par pat"

        # Pre-saved English termination_description still localizes when mode is stored.
        game = GameAnalysis(
            game_id="term-test",
            metadata=GameMetadata(
                white="Alice",
                black="Bob",
                result="0-1",
                termination_mode="resignation",
                termination_description="Bob won by resignation",
            ),
            moves=[],
            summary={"white": {"accuracy": 88.0, "acpl": 22}, "black": {"accuracy": 91.0}},
        )
        item = GameListItemWidget(game, usernames=[], view_mode="detailed")
        qtbot.addWidget(item)
        item_labels = {lbl.text() for lbl in item.findChildren(Label)}
        assert "Bob a gagné par abandon" in item_labels

        report_tab = ReportTab()
        qtbot.addWidget(report_tab)
        report_tab.render(game, user_side="white")
        assert "Bob a gagné par abandon" in report_tab.result_banner_lbl.text()
        assert report_tab.w_circular_acc.side_label.text() == "Blancs"
        assert report_tab.b_circular_acc.side_label.text() == "Noirs"
        assert report_tab.w_circular_acc.acpl_label.text() == "ACPL fr 22"
        assert report_tab.b_circular_acc.acpl_label.text() == "ACPL vide"

        tactics_tab = TacticsTab()
        qtbot.addWidget(tactics_tab)
        assert tactics_tab.side_control._buttons["white"].text() == "Blancs"
        assert tactics_tab.side_control._buttons["black"].text() == "Noirs"
        tactics_tab.set_reports(
            {
                "white": GameTacticsReport(
                    side="white",
                    executed=(
                        GameTacticEntry(
                            role="executed",
                            motif="fork",
                            move_index=0,
                            ply=0,
                            move_label="1. e4",
                            summary="fork",
                        ),
                    ),
                )
            },
            "white",
            {"white": "Alice", "black": "Bob"},
            "1-0",
        )
        tactics_labels = {lbl.text() for lbl in tactics_tab.findChildren(Label)}
        assert "TACTIQUES RÉUSSIES" in tactics_labels
        assert tactics_tab.summary_label.text() == "1 réussie"
    finally:
        runtime.set_catalog_root(None)
        runtime.set_language("en")
