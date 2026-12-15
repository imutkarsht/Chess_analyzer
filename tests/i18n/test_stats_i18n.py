# SPDX-License-Identifier: GPL-3.0-only
"""AST literal audit and English regression tests for the Stats i18n surface."""

from __future__ import annotations

import ast
import json
import re
import shutil
from pathlib import Path
from unittest.mock import MagicMock

from PyQt6.QtWidgets import QLabel

from src.constants import CLASSIFICATION_ORDER
from src.gui.components import StatusBadge
from src.gui.metrics.drill_down_item import DrillDownItemWidget
from src.gui.tactics_meta import (
    TACTICAL_MOTIF_KEYS,
    classification_label,
    motif_meta,
)
from src.gui.views.metrics.advantage_card import AdvantageConversionCard
from src.gui.views.metrics.brilliancy_hall_card import BrilliancyHallCard
from src.gui.views.metrics.card_registry import SORTABLE_BY_KEY
from src.gui.views.metrics.hanging_pieces_card import HangingPiecesCard
from src.gui.views.metrics.openings_list_card import OpeningsListCard
from src.gui.views.metrics.phase_performance_card import PhasePerformanceCard
from src.gui.views.metrics.tactical_themes_card import TacticalThemesCard
from src.gui.views.metrics.time.time_card import TimeManagementCard
from src.gui.views.metrics_view import MetricsWidget
from src.i18n import runtime
from src.workers.metrics import StatsWorker
from tests.support.fakes import make_config

ROOT = Path(__file__).resolve().parents[2]
STATS_FILES = sorted(
    [
        ROOT / "src" / "gui" / "tactics_meta.py",
        ROOT / "src" / "gui" / "views" / "metrics_view.py",
        *(ROOT / "src" / "gui" / "metrics").rglob("*.py"),
        *(ROOT / "src" / "gui" / "views" / "metrics").rglob("*.py"),
    ]
)

# Calls whose first positional argument is user-facing UI text.
_POSITIONAL_TEXT_CALLS = {
    "Label",
    "RichTextLabel",
    "ElidedLabel",
    "Button",
    "StatusBadge",
    "StatCard",
    "EmptyState",
    "PulsingSkeleton",
    "SelectOption",
    "NoClockBanner",
    "show_empty",
    "add_empty",
    "add_row",
    "setText",
    "set_text",
    "setToolTip",
    "setAccessibleName",
    "_show_message_view",
}
_TEXT_KEYWORDS = {
    "title",
    "subtitle",
    "tooltip",
    "description",
    "piece_name",
    "section_title",
    "hero_text",
    "hero_tooltip",
    "hero_subtitle",
    "threshold",
    "text",
    "label",
}
# Non-user-facing symbols, CSS/formatting fragments, or pure delimiters allowed in text args.
_NON_TEXT_LITERALS = {
    "",
    "-",
    "?",
    "!!",
    "•",
    " &nbsp;•&nbsp; ",
    "  •  ",
    " · ",
    " • ",
    "neutral",
    "brilliant",
    "0.0",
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
    """Return only the literal text chunks of an f-string (excluding {...})."""
    parts = [
        value.value
        for value in node.values
        if isinstance(value, ast.Constant) and isinstance(value.value, str)
    ]
    return re.sub(r"<[^>]+>|&\w+;", "", "".join(parts))


def _is_untranslated_text(node: ast.AST) -> bool:
    if _contains_tr_call(node):
        return False
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        val = node.value
        if val in _NON_TEXT_LITERALS:
            return False
        # Strip simple HTML/entities before checking for prose words.
        cleaned = re.sub(r"<[^>]+>|&\w+;", "", val)
        return bool(_HAS_WORD.search(cleaned))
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


def _scan_stats_literals(paths: list[Path]) -> tuple[list[str], list[str]]:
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
                if not (
                    node.args
                    and isinstance(node.args[0], ast.Constant)
                    and isinstance(node.args[0].value, str)
                ):
                    dynamic_tr_calls.append(f"{rel}:{node.lineno}: {ast.unparse(node)}")
                continue

            if name in _POSITIONAL_TEXT_CALLS and node.args:
                idx = 2 if name == "ax.text" else 0
                if idx < len(node.args) and _is_untranslated_text(node.args[idx]):
                    literal_offenders.append(
                        f"{rel}:{node.lineno}: {name}({ast.unparse(node.args[idx])})"
                    )
                if name == "_show_message_view":
                    for arg in node.args[:3]:
                        if _is_untranslated_text(arg):
                            literal_offenders.append(
                                f"{rel}:{node.lineno}: {name}({ast.unparse(arg)})"
                            )
            elif name == "text" and isinstance(node.func, ast.Attribute) and len(node.args) >= 3:
                if _is_untranslated_text(node.args[2]):
                    literal_offenders.append(
                        f"{rel}:{node.lineno}: ax.text({ast.unparse(node.args[2])})"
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
            elif name == "SegmentedControl":
                options_node = node.args[0] if node.args else next(
                    (kw.value for kw in node.keywords if kw.arg == "options"),
                    None,
                )
                if isinstance(options_node, (ast.List, ast.Tuple)):
                    for elt in options_node.elts:
                        if isinstance(elt, ast.Tuple) and elt.elts and _is_untranslated_text(elt.elts[0]):
                            literal_offenders.append(
                                f"{rel}:{node.lineno}: SegmentedControl option {ast.unparse(elt.elts[0])}"
                            )

            for kw in node.keywords:
                if kw.arg in _TEXT_KEYWORDS and _is_untranslated_text(kw.value):
                    literal_offenders.append(
                        f"{rel}:{node.lineno}: {name}(..., {kw.arg}={ast.unparse(kw.value)})"
                    )

    return literal_offenders, dynamic_tr_calls


def test_stats_literal_scanner_catches_raw_ui_strings_and_dynamic_keys(
    tmp_path: Path,
) -> None:
    sample = tmp_path / "sample_card.py"
    sample.write_text(
        'Label("Hardcoded")\n'
        'tr(f"stats.{key}")\n',
        encoding="utf-8",
        newline="\n",
    )
    literals, dynamic = _scan_stats_literals([sample])
    assert len(literals) == 1
    assert len(dynamic) == 1


def test_stats_surface_has_no_untranslated_literals_or_dynamic_tr_keys() -> None:
    literal_offenders, dynamic_tr_calls = _scan_stats_literals(STATS_FILES)
    assert dynamic_tr_calls == [], (
        "All Stats tr()/trn() calls must use static string literal keys:\n"
        + "\n".join(dynamic_tr_calls)
    )
    assert literal_offenders == [], (
        "Found untranslated user-facing string literals in Stats surface:\n"
        + "\n".join(literal_offenders)
    )


def test_stats_motif_and_classification_english_regression() -> None:
    runtime.reset()
    runtime.set_language("en")

    assert len(TACTICAL_MOTIF_KEYS) == 15
    assert motif_meta("hanging_piece").label == "Hanging Piece"
    assert motif_meta("fork").label == "Fork"
    assert (
        motif_meta("fork").description
        == "Double attack against two enemy targets simultaneously"
    )
    assert motif_meta("unknown_motif").label == "Tactic"
    assert motif_meta("unknown_motif").description == "Tactical motif"

    expected_classes = [
        "Brilliant",
        "Great",
        "Best",
        "Excellent",
        "Good",
        "Book",
        "Inaccuracy",
        "Mistake",
        "Miss",
        "Blunder",
    ]
    assert [classification_label(c) for c in CLASSIFICATION_ORDER] == expected_classes
    assert SORTABLE_BY_KEY["accuracy_trend"].title == "Accuracy Trend"
    assert SORTABLE_BY_KEY["tactical_themes"].description == "Motifs behind your mistakes"


def test_stats_cards_english_ui_strings_unchanged(qapp, qtbot) -> None:
    runtime.reset()
    runtime.set_language("en")

    sample_stats = {
        "total": 2,
        "wins": 1,
        "draws": 0,
        "losses": 1,
        "win_rate": 50.0,
        "avg_accuracy": 81.2,
        "clean_games": 1,
        "clean_games_pct": 50.0,
        "filter_applied": {"color": "All Colors", "format": "All Formats", "date": "All Time"},
        "detailed_quality_counts": {"Blunder": 2, "Best": 10},
        "accuracy_history": [80.0, 82.4],
        "phase_stats": {
            "accuracies": {"opening": 84.0, "middlegame": 79.0, "endgame": 0.0},
            "blunders": {"opening": 0, "middlegame": 1, "endgame": 0},
        },
        "tactical_themes": {"fork": 1, "pin": 2},
        "hanging_stats": {
            "total_hung": 1,
            "hanging_blunders": 1,
            "by_piece": {"knight": 1},
            "opponent_hanging_captured": 2,
            "opponent_hanging_missed": 1,
            "captured_by_piece": {"pawn": 2},
        },
        "advantage_stats": {
            "had_winning_advantage": 1,
            "converted_advantage": 1,
            "thrown_losses": 0,
            "squandered_draws": 0,
            "conversion_rate": 100.0,
            "had_losing_position": 0,
            "comeback_drawn_or_won": 0,
            "comeback_wins": 0,
            "comeback_draws": 0,
            "comeback_rate": 0.0,
        },
        "brilliancies": [
            {
                "classification": "Brilliant",
                "san": "Nxf7",
                "move_number": 12,
                "opponent": "OpponentA",
                "game_id": "g1",
                "ply": 23,
            }
        ],
        "detailed_openings": {
            "Sicilian Defense": {
                "name": "Sicilian Defense",
                "eco": "B20",
                "total": 1,
                "wins": 1,
                "draws": 0,
                "losses": 0,
                "win_rate": 100.0,
                "variations": [],
                "avg_acc": 85.0,
                "as_white": 1,
                "as_black": 0,
            }
        },
        "time_stats": {
            "has_clock_data": True,
            "formats": {
                "Blitz": {
                    "games": 1,
                    "wins": 1,
                    "draws": 0,
                    "losses": 0,
                    "win_rate": 100.0,
                    "avg_accuracy": 85.0,
                    "avg_move_time": 4.2,
                    "time_losses": 1,
                }
            },
            "phase_pace": {"opening": {"avg_time": 2.5, "moves_count": 10}},
            "quality_pace": {
                "best": {"avg_time": 3.0, "moves_count": 5},
                "blunder": {"avg_time": 1.5, "moves_count": 1},
            },
            "time_trouble": {
                "normal_moves": 20,
                "normal_blunders": 1,
                "normal_blunder_pct": 5.0,
                "trouble_moves": 4,
                "trouble_blunders": 1,
                "trouble_blunder_pct": 25.0,
                "panic_multiplier": 5.0,
                "total_time_losses": 1,
            },
        },
    }

    phase = PhasePerformanceCard()
    qtbot.addWidget(phase)
    phase.set_stats(sample_stats)
    assert phase.lbl_title.text() == "Phase Performance"
    assert phase.action_badge.text() == "3 Game Phases"

    tactics = TacticalThemesCard()
    qtbot.addWidget(tactics)
    tactics.set_stats(sample_stats)
    assert tactics.lbl_title.text() == "Tactical Motifs & Patterns"

    hanging = HangingPiecesCard()
    qtbot.addWidget(hanging)
    hanging.set_stats(sample_stats)
    assert hanging.lbl_title.text() == "Piece Safety & Awareness"

    adv = AdvantageConversionCard()
    qtbot.addWidget(adv)
    adv.set_stats(sample_stats)
    assert adv.lbl_title.text() == "Advantage Capitalization & Comeback"
    assert adv.action_badge.text() == "100% Conversion"

    brilliancy = BrilliancyHallCard()
    qtbot.addWidget(brilliancy)
    brilliancy.set_stats(sample_stats)
    assert brilliancy.action_badge.text() == "1 Brilliancy"

    openings = OpeningsListCard()
    qtbot.addWidget(openings)
    openings.set_stats(sample_stats)
    assert openings.lbl_title.text() == "Opening Repertoire"

    time_card = TimeManagementCard()
    qtbot.addWidget(time_card)
    time_card.set_stats(sample_stats)
    assert time_card.lbl_title.text() == "Time & Clock Analytics"
    time_card.set_mode("pace")
    time_card.set_mode("trouble")

    dd_item = DrillDownItemWidget(
        {
            "game_id": "g1",
            "opponent": "OpponentA",
            "user_color": "white",
            "ply": 5,
            "san": "Nf3",
            "classification": "Blunder",
            "piece_name": "knight",
            "square": "f3",
        }
    )
    qtbot.addWidget(dd_item)
    badges = [b.text() for b in dd_item.findChildren(StatusBadge)]
    labels = [lbl.text() for lbl in dd_item.findChildren(QLabel)]
    assert "Blunder" in badges
    assert any("Dropped Knight on f3" in text for text in labels)


def test_metrics_filters_keep_canonical_backend_values_across_languages(
    tmp_path, qapp, qtbot, monkeypatch
) -> None:
    shutil.copytree(ROOT / "src" / "i18n" / "catalog" / "en", tmp_path / "en")
    xx_dir = tmp_path / "xx"
    xx_dir.mkdir(parents=True)
    (tmp_path / "languages.json").write_text(
        json.dumps(
            {
                "en": {"native": "English", "status": "source"},
                "xx": {"native": "Testish", "status": "supported"},
            }
        ),
        encoding="utf-8",
    )
    en_stats = json.loads((tmp_path / "en" / "stats.json").read_text("utf-8"))
    en_stats.update(
        {
            "stats.filter.color.all": "Toutes Couleurs",
            "stats.filter.color.white": "Blanc",
            "stats.filter.color.black": "Noir",
            "stats.filter.format.all": "Tous Formats",
            "stats.filter.format.blitz": "Éclair",
        }
    )
    (xx_dir / "stats.json").write_text(json.dumps(en_stats), encoding="utf-8")

    runtime.set_catalog_root(tmp_path)
    runtime.set_language("xx")
    try:
        captured: list[tuple[str, str, str, str]] = []

        def fake_start(self):
            captured.append(
                (
                    self.color_filter,
                    self.format_filter,
                    self.source_filter,
                    self.date_filter,
                )
            )

        monkeypatch.setattr(StatsWorker, "start", fake_start)

        history = MagicMock()
        history.get_games_for_stats.return_value = [{"id": "1"}]
        widget = MetricsWidget(
            make_config(metrics_card_order=[], chesscom_username="UserA", lichess_username=""),
            history,
        )
        qtbot.addWidget(widget)

        # UI displays translated text while storing canonical backend filter values.
        assert widget.combo_color.currentText() == "Toutes Couleurs"
        widget.combo_color.set_current_value("White")
        widget.combo_format.set_current_value("Blitz")
        assert widget.combo_color.currentText() == "Blanc"
        assert widget.combo_format.currentText() == "Éclair"
        assert captured[-1][:2] == ("White", "Blitz")

        widget.reset_filters()
        assert widget.combo_color.currentText() == "Toutes Couleurs"
        assert captured[-1][:2] == ("All Colors", "All Formats")
        widget.stop_worker()
    finally:
        runtime.set_catalog_root(None)
