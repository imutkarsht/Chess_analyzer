# SPDX-License-Identifier: GPL-3.0-only
"""CLDR-style plural category selection for shipped languages.

Only categories the catalog actually provides are used. Adding a language
extends this table; missing languages fall back to the English one/other rule.
"""

from __future__ import annotations

# Languages whose catalog may use more than one/other. Keep this explicit so a
# new language's plural behaviour is a deliberate data change, not a guess.
_SINGLE_ONE = frozenset({"en", "de", "es", "it", "nl", "sv", "da", "nb", "fi", "tr"})
_ZERO_AND_ONE = frozenset({"fr", "pt"})


def plural_category(language: str, number: float) -> str:
    """Return the CLDR plural category for ``number`` in ``language``."""
    if language in _ZERO_AND_ONE:
        return "one" if 0 <= number < 2 else "other"
    if language in _SINGLE_ONE:
        return "one" if number == 1 else "other"
    return "one" if number == 1 else "other"


def required_categories(language: str) -> tuple[str, ...]:
    """Plural categories a complete catalog must provide for ``language``."""
    if language in _ZERO_AND_ONE:
        return ("one", "other")
    return ("one", "other")


__all__ = ["plural_category", "required_categories"]
