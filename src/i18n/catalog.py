# SPDX-License-Identifier: GPL-3.0-only
"""Catalog file access, merging, duplicate detection, and placeholders.

Pure standard library: no Qt, no GUI imports. The runtime merges one file per
namespace; tooling uses the same functions with ``strict=True`` so duplicate
keys and malformed values fail CI instead of silently overwriting.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from string import Formatter
from typing import Any

from src.utils.logger import logger

CATALOG_DIR = Path(__file__).resolve().parent / "catalog"
NON_MESSAGE_FILES = frozenset({"context.json"})
_LANGUAGE_CODE = re.compile(r"^[a-z]{2,8}(?:-[a-z0-9]+)?$")


class CatalogError(ValueError):
    """A catalog file is malformed or internally inconsistent."""


def language_dir(language: str, root: Path | None = None) -> Path:
    """Return the directory for ``language`` under ``root`` (or the package)."""
    if not _LANGUAGE_CODE.match(language):
        raise CatalogError(f"Invalid language code: {language!r}")
    return (root or CATALOG_DIR) / language


def _pairs_hook(strict: bool, source: Path):
    def _hook(pairs):
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result and strict:
                raise CatalogError(f"Duplicate key {key!r} in {source}")
            if key in result:
                logger.warning(f"i18n: duplicate key {key!r} in {source}; using last")
            result[key] = value
        return result

    return _hook


def read_json_object(path: Path, *, strict: bool = False) -> dict[str, Any]:
    """Read one JSON object, optionally rejecting duplicate keys."""
    try:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw, object_pairs_hook=_pairs_hook(strict, path))
    except (OSError, json.JSONDecodeError) as exc:
        raise CatalogError(f"Cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise CatalogError(f"{path} must contain a JSON object")
    return data


def catalog_files(language: str, root: Path | None = None) -> list[Path]:
    """Namespace files for one language, sorted for deterministic merging."""
    directory = language_dir(language, root)
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.glob("*.json")
        if path.name not in NON_MESSAGE_FILES and not path.name.startswith(".")
    )


def load_language_catalog(
    language: str,
    root: Path | None = None,
    *,
    strict: bool = False,
) -> dict[str, Any]:
    """Merge every namespace file for ``language`` into one flat key map."""
    merged: dict[str, Any] = {}
    sources: dict[str, Path] = {}
    for path in catalog_files(language, root):
        for key, value in read_json_object(path, strict=strict).items():
            if key in merged:
                message = f"Duplicate key {key!r} across catalog files ({sources[key]}, {path})"
                if strict:
                    raise CatalogError(message)
                logger.warning(f"i18n: {message}; using last")
            merged[key] = value
            sources[key] = path
    return merged


def is_plural_map(value: Any) -> bool:
    """A catalog value is either a string or a plural-category mapping."""
    return isinstance(value, dict)


def validate_value_shape(key: str, value: Any) -> None:
    """Raise when a value is neither a non-empty string nor a plural map."""
    if isinstance(value, str):
        if not value:
            raise CatalogError(f"Empty translation for {key!r}")
        return
    if isinstance(value, dict) and value:
        for category, text in value.items():
            if not isinstance(category, str) or not isinstance(text, str) or not text:
                raise CatalogError(f"Invalid plural entry {key!r}[{category!r}]")
        if "other" not in value:
            raise CatalogError(f"Plural map {key!r} must include an 'other' form")
        return
    raise CatalogError(f"Unsupported catalog value for {key!r}: {value!r}")


_FORMATTER = Formatter()


def extract_placeholders(template: str) -> set[str]:
    """Named ``{placeholder}`` fields used by one message."""
    names: set[str] = set()
    try:
        for _literal, field_name, _spec, _conversion in _FORMATTER.parse(template):
            if field_name:
                names.add(field_name.split(".", 1)[0].split("[", 1)[0])
    except ValueError as exc:
        raise CatalogError(f"Invalid format string {template!r}: {exc}") from exc
    return names


def message_placeholders(value: Any) -> set[str]:
    """Placeholder names for a string or every form of a plural map."""
    if isinstance(value, dict):
        names: set[str] = set()
        for text in value.values():
            names |= extract_placeholders(text)
        return names
    return extract_placeholders(value)


def render_message(template: str, params: dict[str, Any], *, key: str = "") -> str:
    """Format one message; never crash the UI on missing parameters."""
    try:
        return template.format(**params)
    except (KeyError, IndexError, ValueError) as exc:
        logger.error(f"i18n: cannot format {key or template!r}: {exc}")
        return template


__all__ = [
    "CATALOG_DIR",
    "CatalogError",
    "catalog_files",
    "extract_placeholders",
    "is_plural_map",
    "language_dir",
    "load_language_catalog",
    "message_placeholders",
    "read_json_object",
    "render_message",
    "validate_value_shape",
]
