# SPDX-License-Identifier: GPL-3.0-only
"""Single source of truth for source-hygiene patterns and legacy allowlists.

Both the whole-repository guardrail tests and ``check_changed_hygiene.py``
import these values so a documented exception cannot drift between the two.
"""

from __future__ import annotations

import ast
import re

SPDX_HEADER = "# SPDX-License-Identifier: GPL-3.0-only"

RAW_FONT_ICON = re.compile(r"fa[0-9]*[sbrlbd]\.[a-z0-9-]+")

# Content artwork and app identity assets may still construct QIcons directly.
RAW_QICON_ALLOWLIST = frozenset(
    {
        "src/gui/analysis/moves/cell.py",
        "src/gui/analysis/moves/view.py",
        "src/gui/board/promotion_dialog.py",
        "src/gui/main_window/window.py",
        "src/gui/resources.py",
        "src/gui/views/settings/board_pieces_settings.py",
    }
)

# Brand glyphs and a few Font Awesome 6-only legend glyphs remain explicit
# until they have pack-independent equivalents.
RAW_FONT_ALLOWLIST = frozenset(
    {
        "src/gui/components/layout/welcome_panel.py",
        "src/gui/views/metrics/ending_distribution_card.py",
        "src/gui/views/settings/links_settings.py",
    }
)

SETICON_ALLOWLIST = frozenset(
    {
        "src/gui/analysis/moves/cell.py",
        "src/gui/analysis/moves/view.py",
        "src/gui/main_window/window.py",
        "src/gui/views/history_view.py",
        "src/gui/views/settings/board_pieces_settings.py",
    }
)

# Purpose-built widgets that are not buttons (swatches, star rating, graph nodes).
BUTTON_COMPONENT = "src/gui/components/controls/button.py"
RAW_BUTTON_ALLOWLIST = frozenset(
    {
        "src/gui/analysis/moves/cell.py",
        "src/gui/analysis/variation/graph.py",
        "src/gui/components/controls/star_rating_widget.py",
        "src/gui/views/settings/board_pieces_settings.py",
    }
)

RAW_PUSH_TOOL_CLASSES = frozenset({"QPushButton", "QToolButton"})

# Pixmap-only labels. MiniBoardWidget is imported by shared components, so
# importing IconLabel through the component facade here would create a cycle.
# The share preview keeps an explicitly scaled pixmap for its rendered report.
RAW_LABEL_ALLOWLIST = frozenset(
    {
        "src/gui/board/mini_board.py",
        "src/gui/share/share_report_dialog.py",
    }
)

RAW_LABEL_CLASSES = frozenset({"QLabel"})

# Form controls with no page-specific exceptions: only shared components may
# construct them directly.
RAW_FORM_CONTROLS = frozenset(
    {
        "QCheckBox",
        "QProgressBar",
        "QRadioButton",
        "QSlider",
        "QListWidget",
        "QComboBox",
        "QSpinBox",
        "QDoubleSpinBox",
        "QDateEdit",
        "QTabWidget",
    }
)

# Widgets that legitimately own a raw editor: the central component itself, the
# painted date field's inner editor, and the canvas rename overlay.
RAW_INPUT_ALLOWLIST = frozenset(
    {
        "src/gui/components/controls/input.py",
        "src/gui/components/controls/date_picker.py",
        "src/gui/analysis/variation/graph.py",
    }
)

RAW_INPUT_CLASSES = frozenset(
    {"QLineEdit", "QTextEdit", "QPlainTextEdit", "QSpinBox", "QDoubleSpinBox"}
)

RAW_CONTROL_CLASSES = (
    RAW_PUSH_TOOL_CLASSES | RAW_FORM_CONTROLS | RAW_INPUT_CLASSES | RAW_LABEL_CLASSES
)

CARD_COMPONENT = "src/gui/components/display/card.py"
AD_HOC_CARD_BASES = frozenset(
    {"QFrame", "QWidget", "QPushButton", "QToolButton", "Button"}
)
CARD_OWNED_PROPERTIES = frozenset({"card", "cardVariant", "cardSize", "selected"})
CARD_QSS_ALLOWLIST = frozenset({"HeroCard", "WelcomeCard", "OverlayCard"})
AD_HOC_CARD_QSS = re.compile(r"(?:[A-Za-z0-9_]+)?#([A-Za-z0-9_]+Card)\b")
_QSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def find_card_ast_violations(
    relative: str, tree: ast.AST
) -> list[tuple[int, str]]:
    """Return ``(lineno, message)`` pairs for ad-hoc card patterns in *tree*."""
    if not relative.startswith("src/gui/"):
        return []
    violations: list[tuple[int, str]] = []
    outside_components = not relative.startswith("src/gui/components/")
    for node in ast.walk(tree):
        if (
            outside_components
            and isinstance(node, ast.ClassDef)
            and node.name.endswith("Card")
            and any(
                ast.unparse(base).split(".")[-1] in AD_HOC_CARD_BASES
                for base in node.bases
            )
        ):
            violations.append(
                (
                    node.lineno,
                    f"use Card from src.gui.components instead of ad-hoc {node.name}",
                )
            )
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        ):
            if (
                outside_components
                and node.func.attr == "setObjectName"
                and node.args[0].value.endswith("Card")
            ):
                violations.append(
                    (
                        node.lineno,
                        f"use Card from src.gui.components instead of ad-hoc card objectName {node.args[0].value!r}",
                    )
                )
            elif (
                relative != CARD_COMPONENT
                and node.func.attr == "setProperty"
                and node.args[0].value in CARD_OWNED_PROPERTIES
            ):
                violations.append(
                    (
                        node.lineno,
                        f"use Card methods/CardGroup instead of manual setProperty({node.args[0].value!r}, ...)",
                    )
                )
    return violations


def find_card_qss_violations(text: str) -> list[tuple[int, str]]:
    """Return ``(lineno, selector)`` pairs for ad-hoc ``#...Card`` selectors."""
    cleaned = _QSS_COMMENT.sub(
        lambda match: "\n" * match.group(0).count("\n"), text
    )
    violations: list[tuple[int, str]] = []
    for match in AD_HOC_CARD_QSS.finditer(cleaned):
        if match.group(1) in CARD_QSS_ALLOWLIST:
            continue
        lineno = cleaned.count("\n", 0, match.start()) + 1
        violations.append((lineno, match.group(0)))
    return violations
