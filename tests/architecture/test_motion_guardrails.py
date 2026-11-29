# SPDX-License-Identifier: GPL-3.0-only
"""Guardrails for the central motion contract."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
MOTION_FILE = SRC / "gui" / "theme" / "motion.py"

BANNED_CLASSES = {
    "QPropertyAnimation",
    "QVariantAnimation",
    "QParallelAnimationGroup",
    "QSequentialAnimationGroup",
    "QEasingCurve",
    "QTimeLine",
}
BANNED_METHODS = {"setDuration", "setEasingCurve"}
VISUAL_LOOP_FILES = {
    "src/gui/components/controls/button.py",
    "src/gui/components/feedback/toast.py",
    "src/gui/components/feedback/loading_widget.py",
    "src/gui/components/layout/tour_overlay.py",
    "src/gui/components/lists/sortable_item_list.py",
    "src/gui/main_window/status_bar_mixin.py",
}


def _relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def _python_files():
    return sorted(SRC.rglob("*.py"))


def test_animation_classes_live_only_in_the_motion_module() -> None:
    offenders: list[str] = []
    for path in _python_files():
        if path == MOTION_FILE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.ImportFrom, ast.Import)):
                for alias in node.names:
                    if alias.name in BANNED_CLASSES:
                        offenders.append(
                            f"{_relative(path)}:{node.lineno}: imports {alias.name}"
                        )
    assert offenders == [], (
        "Use Motion.animate/fade/parallel/sequence instead of constructing Qt "
        "animation objects directly:\n" + "\n".join(offenders)
    )


def test_animation_duration_and_easing_are_not_set_outside_motion() -> None:
    offenders: list[str] = []
    for path in _python_files():
        if path == MOTION_FILE:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            if node.func.attr in BANNED_METHODS:
                offenders.append(
                    f"{_relative(path)}:{node.lineno}: {node.func.attr}()"
                )
    assert offenders == [], (
        "Motion durations and easings must come from motion.py:\n"
        + "\n".join(offenders)
    )


def test_visual_loop_intervals_use_motion_tokens() -> None:
    offenders: list[str] = []
    for relative in sorted(VISUAL_LOOP_FILES):
        path = ROOT / relative
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(
                node.func, ast.Attribute
            ):
                continue
            if node.func.attr != "setInterval" or not node.args:
                continue
            if isinstance(node.args[0], ast.Constant) and isinstance(
                node.args[0].value, int
            ):
                offenders.append(
                    f"{relative}:{node.lineno}: raw setInterval("
                    f"{node.args[0].value})"
                )
    assert offenders == [], (
        "Use Motion.interval(MotionInterval.*) for visual loops:\n"
        + "\n".join(offenders)
    )
