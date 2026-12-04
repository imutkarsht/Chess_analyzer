# SPDX-License-Identifier: GPL-3.0-only
"""Guard the test-suite rules that keep CI fast and deterministic."""

from __future__ import annotations

import ast
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TESTS = ROOT / "tests"

SLEEP_CALLS = {"time.sleep", "QTest.qWait"}
SKIP_CALLS = {
    "pytest.mark.skip",
    "pytest.mark.skipif",
    "pytest.mark.xfail",
    "unittest.skip",
    "unittest.skipIf",
}


def _call_path(node: ast.AST) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _sleep_calls(root: Path) -> list[str]:
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            if _call_path(node.func) in SLEEP_CALLS:
                offenders.append(
                    f"{path.relative_to(root).as_posix()}:{node.lineno}"
                )
    return offenders


def _skip_calls_without_reason(root: Path) -> list[str]:
    offenders: list[str] = []
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            decorators = getattr(node, "decorator_list", [])
            for decorator in decorators:
                if _call_path(decorator) in SKIP_CALLS:
                    offenders.append(
                        f"{path.relative_to(root).as_posix()}:"
                        f"{decorator.lineno}: missing reason="
                    )
            if not isinstance(node, ast.Call):
                continue
            if _call_path(node.func) not in SKIP_CALLS:
                continue
            reason = next(
                (
                    keyword.value
                    for keyword in node.keywords
                    if keyword.arg == "reason"
                ),
                None,
            )
            if reason is None or (
                isinstance(reason, ast.Constant)
                and not str(reason.value).strip()
            ):
                offenders.append(
                    f"{path.relative_to(root).as_posix()}:{node.lineno}: "
                    "missing non-empty reason="
                )
    return offenders


def test_tests_do_not_sleep_or_wait() -> None:
    offenders = _sleep_calls(TESTS)
    assert offenders == [], (
        "Run workers synchronously or use bounded signal/layout waits instead "
        "of time.sleep()/QTest.qWait():\n" + "\n".join(offenders)
    )


def test_sleep_scanner_detects_calls(tmp_path: Path) -> None:
    (tmp_path / "module.py").write_text(
        "time.sleep(1)\nQTest.qWait(1)\n",
        encoding="utf-8",
        newline="\n",
    )

    assert _sleep_calls(tmp_path) == ["module.py:1", "module.py:2"]


def test_skips_and_xfails_have_reasons() -> None:
    offenders = _skip_calls_without_reason(TESTS)
    assert offenders == [], (
        "Every skip/skipif/xfail needs a non-empty reason=:\n"
        + "\n".join(offenders)
    )


def test_skip_scanner_detects_missing_reasons(tmp_path: Path) -> None:
    (tmp_path / "module.py").write_text(
        "import pytest\n"
        "@pytest.mark.skip\n"
        "def test_a():\n"
        "    pass\n"
        "@pytest.mark.skipif(True)\n"
        "def test_b():\n"
        "    pass\n"
        '@pytest.mark.skip(reason="platform")\n'
        "def test_c():\n"
        "    pass\n",
        encoding="utf-8",
        newline="\n",
    )

    offenders = _skip_calls_without_reason(tmp_path)

    assert offenders == [
        "module.py:2: missing reason=",
        "module.py:5: missing non-empty reason=",
    ]


PROTECTED_GOLDENS = (
    "accuracy/cases.json",
    "classification/cases.json",
    "tactics/motifs.json",
    "tactics/hanging.json",
    "explanation/cases.json",
)

ASSERTION_HELPERS = {"assert_golden"}
ASSERTION_CONTEXTS = {"raises", "warns", "fail", "waitSignal", "waitUntil"}


def _test_functions(root: Path):
    for path in sorted(root.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef)
            ) and node.name.startswith("test_"):
                yield path, node


def _has_assertion(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            return True
        if not isinstance(child, ast.Call):
            continue
        if isinstance(child.func, ast.Name):
            if child.func.id in ASSERTION_HELPERS or child.func.id == "assert_":
                return True
            continue
        if not isinstance(child.func, ast.Attribute):
            continue
        if child.func.attr.startswith("assert_") or child.func.attr in ASSERTION_CONTEXTS:
            return True
    return False


def test_every_test_has_an_assertion() -> None:
    offenders = [
        f"{path.relative_to(TESTS).as_posix()}::{node.name}"
        for path, node in _test_functions(TESTS)
        if not _has_assertion(node)
    ]

    assert offenders == [], (
        "Every test must assert an observable outcome. Delete scaffolding or "
        "add a real assertion:\n" + "\n".join(offenders)
    )


def test_no_local_config_fakes() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if node.name.startswith("_") and node.name.endswith("Config"):
                offenders.append(
                    f"{path.relative_to(TESTS).as_posix()}:{node.lineno}: {node.name}"
                )

    assert offenders == [], (
        "Use tests.support.fakes.make_config() instead of a local config fake:\n"
        + "\n".join(offenders)
    )


def test_no_cross_test_imports() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module == "tests.support" or node.module.startswith(
                    "tests.support."
                ):
                    continue
                if node.module == "tests" or node.module.startswith("tests."):
                    offenders.append(
                        f"{path.relative_to(TESTS).as_posix()}:{node.lineno}: {node.module}"
                    )
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    is_tests_module = alias.name == "tests" or alias.name.startswith(
                        "tests."
                    )
                    is_support = alias.name == "tests.support" or alias.name.startswith(
                        "tests.support."
                    )
                    if is_tests_module and not is_support:
                        offenders.append(
                            f"{path.relative_to(TESTS).as_posix()}:{node.lineno}: "
                            f"{alias.name}"
                        )

    assert offenders == [], (
        "Import shared helpers from tests.support only:\n" + "\n".join(offenders)
    )


def test_tests_do_not_mutate_sys_path() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "path"
                and isinstance(node.value, ast.Name)
                and node.value.id == "sys"
            ):
                offenders.append(f"{path.relative_to(TESTS).as_posix()}:{node.lineno}")

    assert offenders == [], (
        "Do not mutate sys.path; pytest's pythonpath handles imports:\n"
        + "\n".join(offenders)
    )


def test_no_unittest_testcase_classes() -> None:
    offenders: list[str] = []
    for path in sorted(TESTS.rglob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.ClassDef):
                continue
            if any(ast.unparse(base).endswith("TestCase") for base in node.bases):
                offenders.append(
                    f"{path.relative_to(TESTS).as_posix()}:{node.lineno}: {node.name}"
                )

    assert offenders == [], (
        "Use plain pytest classes, not unittest.TestCase:\n" + "\n".join(offenders)
    )


def test_protected_algorithm_goldens_exist() -> None:
    missing = [
        relative
        for relative in PROTECTED_GOLDENS
        if not (TESTS / "data" / "golden" / relative).is_file()
    ]

    assert missing == [], "Missing protected-algorithm goldens:\n" + "\n".join(missing)


def test_ci_never_updates_goldens() -> None:
    if os.environ.get("CI"):
        assert os.environ.get("UPDATE_GOLDENS") != "1", (
            "CI must compare goldens, not rewrite them"
        )
