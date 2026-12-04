# SPDX-License-Identifier: GPL-3.0-only
"""Load canonical PGN, FEN, and JSON fixtures from ``tests/data``."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def _resolve(relative: str | Path, suffix: str) -> Path:
    path = Path(relative)
    if path.is_absolute():
        return path
    if path.suffix:
        return DATA_DIR / path
    return DATA_DIR / f"{path}.{suffix}"


def _in_directory(directory: str, name: str | Path, suffix: str) -> Path:
    path = Path(name)
    if path.suffix:
        return Path(directory) / path
    return Path(directory) / f"{name}.{suffix}"


@lru_cache(maxsize=128)
def load_text(relative: str | Path) -> str:
    """Return a fixture as UTF-8 text."""
    return _resolve(relative, "txt").read_text(encoding="utf-8")


def load_pgn(name: str | Path) -> str:
    """Return a PGN fixture by name, with or without the ``.pgn`` suffix."""
    return load_text(_in_directory("pgn", name, "pgn"))


def load_fen(name: str | Path) -> str:
    """Return a FEN fixture by name, with or without the ``.fen`` suffix."""
    return load_text(_in_directory("fen", name, "fen")).strip()


def load_json(relative: str | Path) -> Any:
    """Return a parsed JSON fixture."""
    path = Path(relative)
    if not path.suffix:
        path = path.with_suffix(".json")
    return json.loads(load_text(path))
