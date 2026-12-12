# SPDX-License-Identifier: GPL-3.0-only
"""
Chess piece theme loader for custom board rendering.

This module resolves SVG piece graphics from ``assets/pieces/`` and the
user theme directory. The graphics themselves live in external SVG files so
the GPL-3.0 project source and the third-party CC BY-SA / GPLv2+ graphics
remain physically separate.

The piece graphics shipped with the app are the **Cburnett** set, originally
by Colin M.L. Burnett, distributed via Wikimedia Commons:
    https://commons.wikimedia.org/wiki/Category:SVG_chess_pieces
They are dual-licensed under GPLv2+ and CC BY-SA 3.0 (Unported); this project
uses the GPLv2+ option.

They are NOT covered by the GPL-3.0 licence that applies to the rest of this
project. See ``assets/pieces/THIRD-PARTY-README.md`` and the project root
``THIRD-PARTY-NOTICES.md`` file for the full attribution and license terms.

The loader deliberately does not parse path geometry. Each piece is rendered
from its original SVG file directly into a square pixmap, so the root
``viewBox`` is the only coordinate system the app needs to understand.
"""

from __future__ import annotations

import hashlib
import shutil
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import parse as safe_parse

if TYPE_CHECKING:
    from PyQt6.QtGui import QImage

from src.utils.logger import logger
from src.utils.path_utils import get_resource_path, get_user_data_dir

PIECE_ASSETS_DIR = "assets/pieces"
USER_THEMES_DIR_NAME = "themes"

STANDARD_THEME_FILES = {
    "K": "white-king.svg",
    "Q": "white-queen.svg",
    "R": "white-rook.svg",
    "B": "white-bishop.svg",
    "N": "white-knight.svg",
    "P": "white-pawn.svg",
    "k": "black-king.svg",
    "q": "black-queen.svg",
    "r": "black-rook.svg",
    "b": "black-bishop.svg",
    "n": "black-knight.svg",
    "p": "black-pawn.svg",
}

SHORT_THEME_FILES = {
    "K": "wk.svg",
    "Q": "wq.svg",
    "R": "wr.svg",
    "B": "wb.svg",
    "N": "wn.svg",
    "P": "wp.svg",
    "k": "bk.svg",
    "q": "bq.svg",
    "r": "br.svg",
    "b": "bb.svg",
    "n": "bn.svg",
    "p": "bp.svg",
}

# Both the compact Lichess-style names and the descriptive names shipped with
# the built-in set are accepted. Matching is case-insensitive.
THEME_FILE_CANDIDATES = {
    symbol: (SHORT_THEME_FILES[symbol], STANDARD_THEME_FILES[symbol])
    for symbol in STANDARD_THEME_FILES
}

PIECE_THEMES: dict[str, dict[str, str]] = {
    "Standard": STANDARD_THEME_FILES,
}


def get_user_themes_dir() -> str:
    """Return the user theme directory, creating it if necessary."""
    themes_dir = Path(get_user_data_dir()) / USER_THEMES_DIR_NAME
    themes_dir.mkdir(parents=True, exist_ok=True)
    return str(themes_dir)


def _resolve_theme_files(folder: Path) -> tuple[dict[str, str], list[str]]:
    """Resolve the 12 piece files in *folder* without assuming filename case.

    Directory entries keep their real spelling, so the returned paths remain
    valid on case-sensitive filesystems even when the user has ``wP.svg``.
    """
    if not folder.is_dir():
        return {}, [f"Folder does not exist: {folder}"]

    try:
        entries = sorted(folder.iterdir(), key=lambda entry: entry.name.lower())
    except OSError as exc:
        return {}, [f"Cannot read theme folder: {exc}"]

    by_lower: dict[str, list[Path]] = {}
    for entry in entries:
        if entry.is_file() and entry.suffix.lower() == ".svg":
            by_lower.setdefault(entry.name.lower(), []).append(entry)

    resolved: dict[str, str] = {}
    errors: list[str] = []
    for symbol, candidates in THEME_FILE_CANDIDATES.items():
        matches: list[Path] = []
        for candidate in candidates:
            matches.extend(by_lower.get(candidate.lower(), []))

        if not matches:
            errors.append(
                f"{symbol}: expected one of {', '.join(candidates)}"
            )
            continue

        chosen = matches[0]
        for candidate in candidates:
            exact = [path for path in matches if path.name == candidate]
            if exact:
                chosen = exact[0]
                break
        resolved[symbol] = str(chosen)

    return resolved, errors


def _fingerprint_files(files: dict[str, str]) -> str | None:
    """Return a stable SHA-256 fingerprint for one resolved piece set."""
    hasher = hashlib.sha256(b"piece-theme-v1\0")
    try:
        for symbol in sorted(files):
            path = Path(files[symbol])
            size = path.stat().st_size
            hasher.update(symbol.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(size.to_bytes(8, "big"))
            with path.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    hasher.update(chunk)
    except OSError as exc:
        logger.debug(f"Cannot fingerprint piece files: {exc}")
        return None
    return hasher.hexdigest()


def find_duplicate_theme(folder_path: str) -> str | None:
    """Return the registered theme with identical piece files, if any.

    Only the 12 resolved piece SVGs participate. Folder names, extra files,
    and file timestamps are deliberately ignored.
    """
    source_files, errors = _resolve_theme_files(Path(folder_path))
    if errors:
        return None

    source_fingerprint = _fingerprint_files(source_files)
    if source_fingerprint is None:
        return None

    for theme_name in PIECE_THEMES:
        theme_files = _load_theme(theme_name)
        if _fingerprint_files(theme_files) == source_fingerprint:
            return theme_name
    return None


def validate_theme_folder(folder_path: str) -> tuple[bool, list[str]]:
    """Check *folder_path* contains 12 valid, renderable SVG files."""
    folder = Path(folder_path)
    resolved, errors = _resolve_theme_files(folder)
    if errors:
        return False, errors

    for file_path in resolved.values():
        try:
            safe_parse(str(file_path))
        except (ET.ParseError, DefusedXmlException):
            errors.append(f"{Path(file_path).name} is not valid XML/SVG")
        except OSError as exc:
            errors.append(f"{Path(file_path).name}: {exc}")

    if errors:
        return False, errors

    errors.extend(_validate_rendered_pieces(resolved))
    return len(errors) == 0, errors


def _validate_rendered_pieces(resolved: dict[str, str]) -> list[str]:
    """Return errors for SVG files Qt cannot render or that render empty."""
    # Local imports keep the theme loader free of Qt at module import time.
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtSvg import QSvgRenderer

    errors: list[str] = []
    for symbol, file_path in resolved.items():
        renderer = QSvgRenderer(file_path)
        if not renderer.isValid():
            errors.append(f"{Path(file_path).name} is not a renderable SVG")
            continue

        renderer.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
        image = QImage(32, 32, QImage.Format.Format_ARGB32)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            renderer.render(painter)
        finally:
            painter.end()

        if not _image_has_visible_pixels(image):
            errors.append(
                f"{Path(file_path).name} renders no visible {symbol} piece"
            )

    return errors


def _image_has_visible_pixels(image: QImage) -> bool:
    """Return True as soon as one non-transparent pixel is found."""
    for y in range(image.height()):
        for x in range(image.width()):
            if image.pixelColor(x, y).alpha() > 0:
                return True
    return False


def import_theme_from_folder(folder_path: str) -> str | None:
    """Validate, copy, and register a user piece-theme folder.

    Returns the theme name, or None when validation or copying fails.
    """
    is_valid, validation_errors = validate_theme_folder(folder_path)
    if not is_valid:
        logger.error(f"Cannot import theme: {validation_errors}")
        return None

    duplicate = find_duplicate_theme(folder_path)
    if duplicate is not None:
        logger.info(f"Theme {folder_path!r} is already imported as {duplicate!r}")
        return None

    source = Path(folder_path)
    base_name = source.resolve().name or "Imported Theme"

    # "Standard" is reserved for the built-in Cburnett set.
    if base_name == "Standard":
        base_name = "Custom Standard"

    final_name = _unique_theme_name(base_name)
    dest = Path(get_user_themes_dir()) / final_name
    try:
        if dest.is_dir():
            shutil.rmtree(dest)
        elif dest.exists():
            dest.unlink()
        shutil.copytree(source, dest)
    except OSError as exc:
        logger.error(f"Failed to copy theme folder to {dest}: {exc}")
        return None

    scan_user_themes()
    clear_theme_cache()

    logger.info(f"Imported piece theme {final_name!r} from {source}")
    return final_name


def delete_theme(theme_name: str) -> bool:
    """Delete one user-imported theme folder.

    The built-in ``Standard`` theme is never removable, and the target must be
    a direct child of the user theme directory.
    """
    if theme_name == "Standard" or theme_name not in PIECE_THEMES:
        return False

    themes_dir = Path(get_user_themes_dir()).resolve()
    theme_dir = (themes_dir / theme_name).resolve()
    if theme_dir.parent != themes_dir or not theme_dir.is_dir():
        logger.error(f"Refusing to delete unsafe theme path: {theme_dir}")
        return False

    try:
        shutil.rmtree(theme_dir)
    except OSError as exc:
        logger.error(f"Failed to delete piece theme {theme_name!r}: {exc}")
        return False

    scan_user_themes()
    clear_theme_cache()
    logger.info(f"Deleted piece theme {theme_name!r}")
    return True


def _unique_theme_name(base_name: str) -> str:
    """Return *base_name* if unused, otherwise append a counter suffix."""
    if base_name not in PIECE_THEMES:
        return base_name
    counter = 2
    while f"{base_name} ({counter})" in PIECE_THEMES:
        counter += 1
    return f"{base_name} ({counter})"


def scan_user_themes() -> None:
    """Register every complete theme folder in the user theme directory."""
    user_dir = Path(get_user_themes_dir())
    new_themes: dict[str, dict[str, str]] = {"Standard": STANDARD_THEME_FILES}

    try:
        entries = sorted(user_dir.iterdir(), key=lambda entry: entry.name)
    except OSError as exc:
        logger.error(f"Cannot scan user theme directory {user_dir}: {exc}")
        entries = []

    for entry in entries:
        if not entry.is_dir() or entry.name == "Standard":
            continue
        resolved, errors = _resolve_theme_files(entry)
        if errors:
            logger.debug(f"Skipping incomplete theme folder {entry.name!r}: {errors}")
            continue
        new_themes[entry.name] = resolved

    PIECE_THEMES.clear()
    PIECE_THEMES.update(new_themes)


@lru_cache(maxsize=16)
def _load_theme_cached(theme_name: str) -> dict[str, str]:
    return _load_theme(theme_name)


def _load_theme(theme_name: str) -> dict[str, str]:
    """Return ``{piece_symbol: absolute_svg_path}`` for *theme_name*."""
    theme_files = PIECE_THEMES.get(theme_name, STANDARD_THEME_FILES)
    pieces: dict[str, str] = {}
    for symbol, file_path in theme_files.items():
        path = Path(file_path)
        if path.is_absolute():
            pieces[symbol] = str(path)
        else:
            pieces[symbol] = get_resource_path(
                str(Path(PIECE_ASSETS_DIR) / path)
            )
    return pieces


def get_piece_theme_names() -> list[str]:
    return list(PIECE_THEMES.keys())


def get_current_theme_name() -> str:
    from src.utils.config import ConfigManager

    return ConfigManager().piece_theme


def clear_theme_cache() -> None:
    _load_theme_cached.cache_clear()


scan_user_themes()
