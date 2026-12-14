# SPDX-License-Identifier: GPL-3.0-only
"""Central language service: key-based catalogs, one lookup API.

Public API::

    from src.i18n import tr, trn, initialize, set_language

``src.i18n`` is project-owned code, not a third-party package. Catalogs are
JSON under ``catalog/<language>/``; adding a language is data-only.
"""

from __future__ import annotations

from src.i18n.locales import (
    available_languages,
    enabled_language_codes,
    language_native_name,
    load_languages,
    resolve_language,
    system_language_code,
)
from src.i18n.plurals import plural_category, required_categories
from src.i18n.runtime import (
    catalog_root,
    configured_language,
    current_language,
    initialize,
    reset,
    set_catalog_root,
    set_language,
    tr,
    trn,
)

__all__ = [
    "available_languages",
    "catalog_root",
    "configured_language",
    "current_language",
    "enabled_language_codes",
    "initialize",
    "language_native_name",
    "load_languages",
    "plural_category",
    "required_categories",
    "reset",
    "resolve_language",
    "set_catalog_root",
    "set_language",
    "system_language_code",
    "tr",
    "trn",
]
