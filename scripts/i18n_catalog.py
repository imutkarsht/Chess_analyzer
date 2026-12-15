#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Maintain language catalogs: validate, sort, search, scaffold.

Stdlib only. Never touches runtime imports: the same catalog functions serve
the app and this tool, with ``strict=True`` for duplicate keys.

Usage:
    python scripts/i18n_catalog.py check [--strict]
    python scripts/i18n_catalog.py sort
    python scripts/i18n_catalog.py find fork
    python scripts/i18n_catalog.py missing fr
    python scripts/i18n_catalog.py new stats.example.title "Example"
    python scripts/i18n_catalog.py sync-settings
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.i18n.catalog import (  # noqa: E402 - path setup above
    CATALOG_DIR,
    CatalogError,
    catalog_files,
    load_language_catalog,
    message_placeholders,
    read_json_object,
    validate_value_shape,
)
from src.i18n.locales import (  # noqa: E402 - imports follow sys.path setup
    SOURCE_STATUS,
    SUPPORTED_STATUS,
    load_languages,
)
from src.i18n.plurals import required_categories  # noqa: E402 - imports follow sys.path setup

SOURCE_ROOT = ROOT / "src"
_UNSET = object()


def _resolved_root(value: str | None) -> Path:
    return Path(value).resolve() if value else CATALOG_DIR


def _report(message: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    print(message, file=stream)


def _sorted_keys(path: Path) -> list[str]:
    data = read_json_object(path, strict=True)
    return list(data.keys())


def _is_sorted(path: Path) -> bool:
    keys = _sorted_keys(path)
    return keys == sorted(keys)


def _validate_messages(catalog: dict, *, language: str) -> list[str]:
    errors: list[str] = []
    for key, value in catalog.items():
        try:
            validate_value_shape(key, value)
        except CatalogError as exc:
            errors.append(f"{language}: {exc}")
            continue
        if isinstance(value, dict):
            categories = required_categories(language)
            missing = [category for category in categories if category not in value]
            if missing:
                errors.append(
                    f"{language}:{key} missing plural categories {missing}"
                )
    return errors


def _used_keys(source_root: Path = SOURCE_ROOT) -> set[str]:
    """Every static key passed to tr()/trn() under ``source_root`` (plus visible SettingSpecs)."""
    used: set[str] = set()
    for path in source_root.rglob("*.py"):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except (OSError, SyntaxError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            function = node.func
            name = getattr(function, "id", None) or getattr(function, "attr", None)
            if name not in {"tr", "trn"} or not node.args:
                continue
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                used.add(first.value)
    if source_root == SOURCE_ROOT:
        try:
            from src.config.settings_schema import SETTINGS
        except Exception:  # noqa: BLE001 - schema lookup failure is reported separately
            SETTINGS = ()
        for spec in SETTINGS:
            if not spec.ui or spec.tier == "internal":
                continue
            used.add(spec.label)
            used.add(spec.description)
            for choice in spec.choices:
                used.add(choice.label)
    return used


def _context_errors(root: Path, english: dict) -> list[str]:
    context_path = root / "en" / "context.json"
    if not context_path.exists():
        return []
    try:
        context = read_json_object(context_path, strict=True)
    except CatalogError as exc:
        return [f"context.json: {exc}"]
    errors: list[str] = []
    for key, note in context.items():
        if key not in english:
            errors.append(f"context.json references unknown key {key!r}")
        if not isinstance(note, str) or not note.strip():
            errors.append(f"context.json note for {key!r} must be non-empty text")
    return errors


def check_catalog(
    root: Path | None = None,
    *,
    source_root: Path | None | object = _UNSET,
    strict: bool = False,
) -> int:
    resolved_source = (
        SOURCE_ROOT if root is None else None
    ) if source_root is _UNSET else source_root
    root = _resolved_root(str(root) if root else None)
    languages = load_languages(root)
    if "en" not in languages:
        _report("error: en must be present in languages.json", error=True)
        return 1

    try:
        english = load_language_catalog("en", root, strict=True)
    except CatalogError as exc:
        _report(f"error: {exc}", error=True)
        return 1

    errors = _validate_messages(english, language="en")
    warnings: list[str] = []

    for path in catalog_files("en", root):
        if not _is_sorted(path):
            errors.append(f"{path.name} is not sorted; run: i18n_catalog.py sort")

    errors.extend(_context_errors(root, english))

    for code, entry in sorted(languages.items()):
        if code == "en":
            continue
        if not (root / code).is_dir():
            message = f"{code}: catalog directory missing"
            (errors if entry["status"] in {SOURCE_STATUS, SUPPORTED_STATUS} else warnings).append(
                message
            )
            continue
        try:
            catalog = load_language_catalog(code, root, strict=True)
        except CatalogError as exc:
            errors.append(str(exc))
            continue

        missing = sorted(set(english) - set(catalog))
        extra = sorted(set(catalog) - set(english))
        target = (
            errors
            if entry["status"] in {SOURCE_STATUS, SUPPORTED_STATUS}
            else warnings
        )
        if missing:
            target.append(f"{code}: {len(missing)} missing keys (first: {missing[0]})")
        if extra:
            target.append(f"{code}: stale keys not in English: {', '.join(extra[:3])}")
        target.extend(_validate_messages(catalog, language=code))
        for key, value in catalog.items():
            if key not in english:
                continue
            expected = message_placeholders(english[key])
            actual = message_placeholders(value)
            if expected != actual:
                target.append(
                    f"{code}:{key} placeholders {sorted(actual)} != {sorted(expected)}"
                )

    if resolved_source is not None:
        used = _used_keys(resolved_source)
        missing_en = sorted(used - set(english))
        if missing_en:
            errors.append(
                f"en: {len(missing_en)} referenced keys missing from catalog "
                f"(first: {missing_en[0]})"
            )
        stale = sorted(set(english) - used)
        if stale:
            msg = (
                f"en: {len(stale)} keys not found in tr()/trn() calls "
                f"(first: {stale[0]})"
            )
            (errors if strict else warnings).append(msg)

    for warning in warnings:
        _report(f"warning: {warning}", error=True)
    for error in errors:
        _report(f"error: {error}", error=True)

    if errors:
        _report(f"FAILED: {len(errors)} error(s), {len(warnings)} warning(s)", error=True)
        return 1
    _report(f"OK: {len(english)} English keys, {len(languages)} language(s)")
    return 0


def sort_catalog(root: Path | None = None) -> int:
    root = _resolved_root(str(root) if root else None)
    languages = load_languages(root)
    changed = 0
    for code in sorted(languages):
        for path in catalog_files(code, root):
            data = read_json_object(path, strict=True)
            ordered = dict(sorted(data.items()))
            rendered = json.dumps(ordered, ensure_ascii=False, indent=2) + "\n"
            if path.read_text(encoding="utf-8") != rendered:
                path.write_text(rendered, encoding="utf-8")
                changed += 1
    _report(f"Sorted catalogs: {changed} file(s) changed")
    return 0


def find_in_catalogs(term: str, root: Path | None = None) -> int:
    root = _resolved_root(str(root) if root else None)
    needle = term.lower()
    hits = 0
    for code, _entry in sorted(load_languages(root).items()):
        try:
            catalog = load_language_catalog(code, root)
        except CatalogError:
            continue
        for key, value in catalog.items():
            texts = value.values() if isinstance(value, dict) else (value,)
            if needle in key.lower() or any(needle in text.lower() for text in texts):
                display = " | ".join(texts)
                _report(f"{code}\t{key}\t{display}")
                hits += 1
    _report(f"{hits} match(es)")
    return 0 if hits else 1


def missing_keys(language: str, root: Path | None = None) -> int:
    root = _resolved_root(str(root) if root else None)
    english = load_language_catalog("en", root, strict=True)
    catalog = load_language_catalog(language, root, strict=True)
    missing = sorted(set(english) - set(catalog))
    for key in missing:
        _report(key)
    _report(f"{language}: {len(missing)} missing of {len(english)}")
    return 1 if missing else 0


def add_key(key: str, text: str, root: Path | None = None) -> int:
    root = _resolved_root(str(root) if root else None)
    if not key or "." not in key:
        _report("error: keys must be dotted (namespace.area.field)", error=True)
        return 1
    namespace = key.split(".", 1)[0]
    path = root / "en" / f"{namespace}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    data = read_json_object(path, strict=True) if path.exists() else {}
    if key in data:
        _report(f"error: {key} already exists", error=True)
        return 1
    data[key] = text
    path.write_text(
        json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _report(f"Added {key} to en/{namespace}.json")
    return 0


def _scaffold_value(spec, key: str) -> str:
    """Default English placeholder when scaffolding missing SettingSpec keys."""
    if key == spec.label:
        return spec.key.replace("_", " ").capitalize()
    if key == spec.description:
        return f"Configure {spec.key.replace('_', ' ')}."
    slug = key.rsplit(".", 1)[-1]
    return slug.replace("_", " ").capitalize()


def sync_settings(root: Path | None = None) -> int:
    """Scaffold English keys for every visible SettingSpec and choice."""
    root = _resolved_root(str(root) if root else None)
    try:
        from src.config.settings_schema import SETTINGS
    except Exception as exc:  # noqa: BLE001 - report schema import failure to the user
        _report(f"error: cannot import settings schema: {exc}", error=True)
        return 1

    path = root / "en" / "settings.json"
    data = read_json_object(path, strict=True) if path.exists() else {}
    added = 0
    for spec in SETTINGS:
        if not spec.ui or spec.tier == "internal":
            continue
        expected_keys = [spec.label, spec.description, *(c.label for c in spec.choices)]
        for key in expected_keys:
            if key not in data:
                data[key] = _scaffold_value(spec, key)
                added += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dict(sorted(data.items())), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    _report(f"sync-settings: {added} key(s) added")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", help="catalog root (default: src/i18n/catalog)")
    sub = parser.add_subparsers(dest="command", required=True)

    check_cmd = sub.add_parser("check", help="validate catalogs")
    check_cmd.add_argument(
        "--strict",
        action="store_true",
        help="fail on unused English catalog keys as well as errors",
    )
    sub.add_parser("sort", help="sort every catalog file")
    find = sub.add_parser("find", help="search keys and text")
    find.add_argument("term")
    missing = sub.add_parser("missing", help="list keys missing in a language")
    missing.add_argument("language")
    new = sub.add_parser("new", help="add a key to the English catalog")
    new.add_argument("key")
    new.add_argument("text")
    sub.add_parser("sync-settings", help="scaffold SettingSpec keys")

    args = parser.parse_args(argv)
    root = args.root
    if args.command == "check":
        return check_catalog(root, strict=args.strict)
    if args.command == "sort":
        return sort_catalog(root)
    if args.command == "find":
        return find_in_catalogs(args.term, root)
    if args.command == "missing":
        return missing_keys(args.language, root)
    if args.command == "new":
        return add_key(args.key, args.text, root)
    if args.command == "sync-settings":
        return sync_settings(root)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
