# SPDX-License-Identifier: GPL-3.0-only
"""Central widget ownership guardrails.

These rules span the whole GUI, so they belong with the architecture guards
rather than in one component's behaviour tests.
"""

from __future__ import annotations

import ast
from pathlib import Path

from scripts.hygiene_rules import (
    BUTTON_COMPONENT,
    RAW_BUTTON_ALLOWLIST,
    RAW_FORM_CONTROLS,
    RAW_INPUT_ALLOWLIST,
    RAW_INPUT_CLASSES,
    RAW_LABEL_ALLOWLIST,
    RAW_PUSH_TOOL_CLASSES,
    find_card_ast_violations,
    find_card_qss_violations,
)

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
GUI = SRC / "gui"


def test_no_raw_push_or_tool_buttons_outside_the_central_component():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative == BUTTON_COMPONENT or relative in RAW_BUTTON_ALLOWLIST:
            continue
        text = path.read_text(encoding="utf-8")
        if any(f"{name}(" in text for name in RAW_PUSH_TOOL_CLASSES):
            offenders.append(relative)

    assert offenders == []


def test_no_raw_form_controls_outside_the_central_components():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative.startswith("src/gui/components/"):
            continue
        text = path.read_text(encoding="utf-8")
        for constructor in RAW_FORM_CONTROLS:
            if f"{constructor}(" in text:
                offenders.append(f"{relative}: {constructor}")
    assert offenders == []


def test_no_raw_labels_outside_shared_components_or_pixmap_allowlist():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if (
            relative.startswith("src/gui/components/")
            or relative in RAW_LABEL_ALLOWLIST
        ):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "QLabel"
            ):
                offenders.append(f"{relative}:{node.lineno} constructs QLabel")

    assert offenders == []


def test_no_qthread_subclasses_outside_the_workers_package():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative.startswith("src/workers/"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if any(ast.unparse(base).endswith("QThread") for base in node.bases):
                offenders.append(f"{relative}:{node.name}")
    assert offenders == []


def test_no_raw_message_boxes_outside_the_shared_dialogs():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative == "src/gui/components/dialogs.py":
            continue
        if "QMessageBox" in path.read_text(encoding="utf-8"):
            offenders.append(relative)
    assert offenders == []


def test_no_raw_text_widgets_outside_the_central_component():
    offenders = []
    for path in SRC.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative in RAW_INPUT_ALLOWLIST:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in RAW_INPUT_CLASSES
            ):
                offenders.append(f"{relative}:{node.lineno} constructs {node.func.id}")

    assert offenders == []


def test_central_buttons_are_not_restyled_or_reiconed_manually():
    """Button owns its QSS/icon; callers must use refresh_styles/set_icon_spec."""
    factories = {"Button"}
    overrides = {"setStyleSheet", "setIcon", "setIconSize"}
    offenders = []

    for path in GUI.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative == "src/gui/components/controls/button.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))

        button_names: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value = node.value
            if not (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id in factories
            ):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            button_names.update(ast.unparse(target) for target in targets)

        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            if node.func.attr not in overrides:
                continue
            if ast.unparse(node.func.value) in button_names:
                offenders.append(
                    f"{relative}:{node.lineno} calls {node.func.attr} on a Button"
                )

    assert offenders == []


def test_no_ad_hoc_card_widgets_properties_or_qss():
    """Cards outside components must build on Card and omit ad-hoc card QSS."""
    offenders: list[str] = []
    for path in GUI.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for lineno, message in find_card_ast_violations(relative, tree):
            offenders.append(f"{relative}:{lineno} {message}")

    theme_files = [
        GUI / "theme" / "theme_template.qss",
        *(GUI / "theme" / "bundles").glob("*.py"),
    ]
    for theme_file in theme_files:
        relative = theme_file.relative_to(ROOT).as_posix()
        text = theme_file.read_text(encoding="utf-8")
        for lineno, selector in find_card_qss_violations(text):
            offenders.append(f"{relative}:{lineno} defines legacy selector {selector}")

    assert offenders == []


def test_text_buttons_do_not_pin_fixed_height():
    """Text buttons must use minimum height/size variants so tall scripts never clip."""
    offenders: list[str] = []

    for path in GUI.rglob("*.py"):
        relative = path.relative_to(ROOT).as_posix()
        if relative == "src/gui/components/controls/button.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))

        text_button_names: set[str] = set()
        for node in ast.walk(tree):
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            value = node.value
            if not (
                isinstance(value, ast.Call)
                and isinstance(value.func, ast.Name)
                and value.func.id == "Button"
            ):
                continue
            is_icon_only = any(
                kw.arg == "icon_position"
                and isinstance(kw.value, ast.Constant)
                and kw.value.value == "only"
                for kw in value.keywords
            )
            if is_icon_only:
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            text_button_names.update(ast.unparse(target) for target in targets)

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "setFixedHeight"
                and ast.unparse(node.func.value) in text_button_names
            ):
                offenders.append(
                    f"{relative}:{node.lineno} calls setFixedHeight on a text Button"
                )

    assert offenders == []
