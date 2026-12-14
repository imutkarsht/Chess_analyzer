# SPDX-License-Identifier: GPL-3.0-only
"""Language registry, system locale detection, and deterministic resolution."""

from __future__ import annotations

import json
import locale
import os
import sys
from pathlib import Path

from src.i18n.catalog import CATALOG_DIR
from src.utils.logger import logger

SOURCE_STATUS = "source"
SUPPORTED_STATUS = "supported"
PREVIEW_STATUS = "preview"
_ENABLED_STATUSES = frozenset({SOURCE_STATUS, SUPPORTED_STATUS})
_KNOWN_STATUSES = frozenset({SOURCE_STATUS, SUPPORTED_STATUS, PREVIEW_STATUS})


def registry_path(root: Path | None = None) -> Path:
    return (root or CATALOG_DIR) / "languages.json"


def load_languages(root: Path | None = None) -> dict[str, dict]:
    """Read ``languages.json``; malformed entries are ignored with a warning."""
    path = registry_path(root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error(f"i18n: cannot read language registry {path}: {exc}")
        return {"en": {"native": "English", "english": "English", "status": SOURCE_STATUS}}
    if not isinstance(data, dict):
        logger.error(f"i18n: language registry {path} must be an object")
        return {}

    languages: dict[str, dict] = {}
    for code, entry in data.items():
        if not isinstance(code, str) or not isinstance(entry, dict):
            logger.warning(f"i18n: ignoring malformed language entry {code!r}")
            continue
        status = entry.get("status", PREVIEW_STATUS)
        if status not in _KNOWN_STATUSES:
            logger.warning(f"i18n: unknown status {status!r} for {code!r}")
            continue
        native = entry.get("native") or entry.get("english") or code
        languages[code] = {
            "native": str(native),
            "english": str(entry.get("english") or native),
            "status": status,
            "plural": str(entry.get("plural") or code),
        }
    return languages


def available_languages(
    root: Path | None = None, *, include_preview: bool = False
) -> list[tuple[str, str]]:
    """Selectable languages as ``(code, native name)``; English first."""
    languages = load_languages(root)
    allowed = set(_ENABLED_STATUSES)
    if include_preview:
        allowed.add(PREVIEW_STATUS)
    codes = [code for code, entry in languages.items() if entry["status"] in allowed]
    codes.sort(key=lambda code: (code != "en", languages[code]["native"].lower()))
    return [(code, languages[code]["native"]) for code in codes]


def enabled_language_codes(
    root: Path | None = None, *, include_preview: bool = False
) -> list[str]:
    return [code for code, _native in available_languages(root, include_preview=include_preview)]


def _normalise_locale(value: str | None) -> str:
    """``fr_FR.UTF-8`` -> ``fr``; empty/C/POSIX -> ``en``."""
    if not value:
        return ""
    code = value.strip().split(":", 1)[0].split(".", 1)[0].replace("-", "_")
    code = code.split("_", 1)[0].lower()
    if code in {"", "c", "posix"}:
        return ""
    return code if code.isalpha() and 2 <= len(code) <= 8 else ""


def _windows_locale_code() -> str:
    try:
        import ctypes

        lcid = ctypes.windll.kernel32.GetUserDefaultUILanguage()
        name = locale.windows_locale.get(lcid, "")
        return _normalise_locale(name)
    except Exception:
        return ""


def system_language_code() -> str:
    """Detect the OS UI language without importing Qt."""
    for variable in ("LC_ALL", "LC_MESSAGES", "LANG", "LANGUAGE"):
        code = _normalise_locale(os.environ.get(variable))
        if code:
            return code
    if sys.platform == "win32":
        code = _windows_locale_code()
        if code:
            return code
    try:
        code = _normalise_locale(locale.getlocale()[0])
    except Exception:
        code = ""
    return code or "en"


def resolve_language(
    setting: str | None,
    system_code: str | None = None,
    *,
    root: Path | None = None,
) -> str:
    """Resolve the active code: explicit setting, then system, then English.

    Explicit preview languages are honoured for local testing; the system
    locale only auto-selects maintainer-enabled (source/supported) languages.
    """
    languages = load_languages(root)
    if setting and setting != "system" and setting in languages:
        return setting

    enabled = {
        code for code, entry in languages.items() if entry["status"] in _ENABLED_STATUSES
    }
    code = (system_code or system_language_code()).lower()
    if code in enabled:
        return code
    if "en" in languages:
        return "en"
    return next(iter(enabled), "en")


def language_native_name(code: str, root: Path | None = None) -> str:
    return load_languages(root).get(code, {}).get("native", code)


__all__ = [
    "SOURCE_STATUS",
    "SUPPORTED_STATUS",
    "PREVIEW_STATUS",
    "available_languages",
    "enabled_language_codes",
    "language_native_name",
    "load_languages",
    "registry_path",
    "resolve_language",
    "system_language_code",
]
