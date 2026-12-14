# SPDX-License-Identifier: GPL-3.0-only
"""Translation runtime: active catalog, ``tr``/``trn``, fallback, state.

Qt-free. The GUI and backend both call these functions; language selection is
resolved once at startup and the active catalog is swapped only on restart.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.i18n.catalog import (
    CATALOG_DIR,
    load_language_catalog,
    render_message,
)
from src.i18n.locales import (
    available_languages,
    load_languages,
    resolve_language,
    system_language_code,
)
from src.i18n.plurals import plural_category
from src.utils.logger import logger

_active_code: str | None = None
_active_catalog: dict[str, Any] = {}
_english_catalog: dict[str, Any] = {}
_catalog_root: Path | None = None
_missing_logged: set[str] = set()


def set_catalog_root(root: Path | None) -> None:
    """Point the runtime at an alternate catalog root (tests and tooling)."""
    global _catalog_root
    _catalog_root = root
    reset()


def catalog_root() -> Path:
    return _catalog_root or CATALOG_DIR


def _ensure_english() -> dict[str, Any]:
    global _english_catalog
    if not _english_catalog:
        try:
            _english_catalog = load_language_catalog("en", catalog_root())
        except Exception as exc:  # noqa: BLE001 - never break the UI on bad data
            logger.error(f"i18n: cannot load English catalog: {exc}")
            _english_catalog = {}
    return _english_catalog


def set_language(code: str | None) -> str:
    """Load and activate ``code``; falls back to English when incomplete."""
    global _active_code, _active_catalog
    english = _ensure_english()
    target = (code or "en").lower()
    catalog: dict[str, Any] = {}
    if target != "en":
        try:
            catalog = load_language_catalog(target, catalog_root())
        except Exception as exc:  # noqa: BLE001 - a broken catalog must not break startup
            logger.error(f"i18n: cannot load language {target!r}: {exc}")
            catalog = {}
        if not catalog:
            logger.warning(f"i18n: language {target!r} is empty or missing; using English")
            target = "en"
    if target == "en":
        catalog = english
    _active_code = target
    _active_catalog = catalog
    _missing_logged.clear()
    logger.info(f"i18n: active language {target!r}")
    return target


def reset() -> None:
    """Clear runtime state; used by tests and before re-initialization."""
    global _active_code, _active_catalog, _english_catalog
    _active_code = None
    _active_catalog = {}
    _english_catalog = {}
    _missing_logged.clear()


def current_language() -> str:
    """Active language code; English when not initialized."""
    return _active_code or "en"


def initialize() -> str:
    """Register installed languages and activate the configured language."""
    try:
        from src.config.settings_schema import register_choice_values

        register_choice_values(
            "app_language",
            list(load_languages(catalog_root()).keys()),
        )
    except Exception:  # noqa: BLE001 - registry must never block startup
        logger.warning("i18n: could not register app_language choices", exc_info=True)

    setting: str | None = "system"
    try:
        from src.utils.config import ConfigManager

        value = ConfigManager().app_language
        if isinstance(value, str) and value:
            setting = value
    except Exception:  # noqa: BLE001 - fall back to system when config is unavailable
        logger.warning("i18n: could not read app_language; using system", exc_info=True)

    code = resolve_language(setting, system_language_code(), root=catalog_root())
    return set_language(code)


def configured_language() -> str:
    """Active UI language; falls back to resolving config for early callers."""
    if _active_code:
        return _active_code
    setting: str | None = "system"
    try:
        from src.utils.config import ConfigManager

        value = ConfigManager().app_language
        if isinstance(value, str) and value:
            setting = value
    except Exception:  # noqa: BLE001 - fall back to system when config is unavailable
        pass
    return resolve_language(setting, system_language_code(), root=catalog_root())


def _lookup(key: str) -> Any | None:
    if key in _active_catalog:
        return _active_catalog[key]
    english = _ensure_english()
    if key in english:
        if key not in _missing_logged:
            _missing_logged.add(key)
            logger.warning(
                f"i18n: missing {current_language()!r} translation for {key!r}; using English"
            )
        return english[key]
    if key not in _missing_logged:
        _missing_logged.add(key)
        logger.error(f"i18n: unknown catalog key {key!r}")
    return None


def tr(key: str, **params: Any) -> str:
    """Translate ``key`` with named placeholders and English fallback."""
    value = _lookup(key)
    if value is None:
        return key
    if isinstance(value, dict):
        value = value.get("other") or next(iter(value.values()), key)
    text = str(value)
    if not params:
        return text  # hot path: most labels have no placeholders
    return render_message(text, params, key=key)


def trn(key: str, number: int | float, **params: Any) -> str:
    """Translate a plural message for ``number`` with the active language."""
    value = _lookup(key)
    if value is None:
        return key

    params = {**params, "n": number}
    if isinstance(value, dict):
        category = plural_category(current_language(), number)
        template = value.get(category) or value.get("other") or next(iter(value.values()))
    else:
        template = value
    return render_message(str(template), params, key=key)


__all__ = [
    "available_languages",
    "catalog_root",
    "configured_language",
    "current_language",
    "initialize",
    "reset",
    "set_catalog_root",
    "set_language",
    "tr",
    "trn",
]
