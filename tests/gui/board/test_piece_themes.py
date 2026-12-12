# SPDX-License-Identifier: GPL-3.0-only
"""Tests for the source-SVG piece theme loader and bounded renderer."""

import shutil
from pathlib import Path

import pytest
from PyQt6.QtCore import QSize

from src.gui.board.piece_themes import (
    PIECE_THEMES,
    SHORT_THEME_FILES,
    STANDARD_THEME_FILES,
    _load_theme,
    _load_theme_cached,
    _resolve_theme_files,
    clear_theme_cache,
    delete_theme,
    find_duplicate_theme,
    get_piece_theme_names,
    get_user_themes_dir,
    import_theme_from_folder,
    scan_user_themes,
    validate_theme_folder,
)
from src.utils.path_utils import get_resource_path

_MIXED_CASE_FILES = {
    "K": "wK.svg",
    "Q": "wQ.svg",
    "R": "wR.svg",
    "B": "wB.svg",
    "N": "wN.svg",
    "P": "wP.svg",
    "k": "bK.svg",
    "q": "bQ.svg",
    "r": "bR.svg",
    "b": "bB.svg",
    "n": "bN.svg",
    "p": "bP.svg",
}

_SIMPLE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 50 50">'
    '<path d="M8 45 L25 8 L42 45 Z" fill="#f0f0f0"/>'
    "</svg>"
)

_GRADIENT_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="50mm" height="50mm" '
    'viewBox="0 0 50 50">'
    '<linearGradient id="a" x1="0" y1="0" x2="1" y2="0">'
    '<stop offset="0" stop-color="#ff0000"/>'
    '<stop offset="1" stop-color="#ff0000"/>'
    "</linearGradient>"
    '<path d="M8 45 L25 8 L42 45 Z" fill="url(#a)"/>'
    "</svg>"
)


@pytest.fixture
def restore_piece_themes():
    """Restore the registry and remove theme folders created by the test."""
    from src.gui.board import piece_themes

    themes_dir = Path(get_user_themes_dir())
    existing = {
        entry.name for entry in themes_dir.iterdir() if entry.is_dir()
    }
    original = dict(piece_themes.PIECE_THEMES)
    yield piece_themes

    for entry in themes_dir.iterdir():
        if entry.is_dir() and entry.name not in existing:
            shutil.rmtree(entry, ignore_errors=True)
    piece_themes.PIECE_THEMES.clear()
    piece_themes.PIECE_THEMES.update(original)
    piece_themes.clear_theme_cache()


def _write_theme(
    folder: Path,
    *,
    names: dict[str, str] | None = None,
    svg: str = _SIMPLE_SVG,
    skip: set[str] | None = None,
) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for symbol, filename in (names or SHORT_THEME_FILES).items():
        if skip and symbol in skip:
            continue
        (folder / filename).write_text(svg, encoding="utf-8")


def test_standard_theme_assets_exist():
    """Each built-in piece file exists outside src/."""
    assert set(STANDARD_THEME_FILES) == set("KQRBNPkqrbnp")
    assert len(STANDARD_THEME_FILES) == 12

    for filename in STANDARD_THEME_FILES.values():
        asset_path = Path(get_resource_path(str(Path("assets/pieces") / filename)))
        assert asset_path.is_file(), f"Missing piece file: {asset_path}"
        assert "src" not in asset_path.parts


def test_load_theme_returns_absolute_source_paths():
    """The loader hands consumers renderable source paths, not SVG fragments."""
    paths = _load_theme("Standard")

    assert set(paths) == set(STANDARD_THEME_FILES)
    for file_path in paths.values():
        path = Path(file_path)
        assert path.is_absolute()
        assert path.is_file()


def test_piece_theme_names_and_lookup():
    """Theme naming and lookup dictionaries maintain compatibility."""
    names = get_piece_theme_names()

    assert "Standard" in names
    assert isinstance(names, list)
    assert "Standard" in PIECE_THEMES
    assert PIECE_THEMES["Standard"] is STANDARD_THEME_FILES


def test_piece_themes_caching():
    """Theme path resolution is cached between board repaints."""
    _load_theme_cached.cache_clear()
    assert _load_theme_cached.cache_info().hits == 0

    _load_theme_cached("Standard")
    assert _load_theme_cached.cache_info().misses == 1

    _load_theme_cached("Standard")
    assert _load_theme_cached.cache_info().hits == 1


def test_resolve_theme_files_accepts_mixed_case(tmp_path):
    """Lichess-style ``wP.svg`` names resolve without renaming files."""
    _write_theme(tmp_path, names=_MIXED_CASE_FILES)

    resolved, errors = _resolve_theme_files(tmp_path)

    assert errors == []
    assert Path(resolved["K"]).name == "wK.svg"
    assert Path(resolved["p"]).name == "bP.svg"


def test_validate_theme_folder_accepts_mixed_case(qapp, tmp_path):
    """A complete mixed-case folder is importable."""
    _write_theme(tmp_path, names=_MIXED_CASE_FILES)

    is_valid, errors = validate_theme_folder(str(tmp_path))

    assert is_valid, errors


def test_validate_theme_folder_reports_missing_files(qapp, tmp_path):
    """Missing piece files are reported with the expected symbol."""
    _write_theme(tmp_path, skip={"P"})

    is_valid, errors = validate_theme_folder(str(tmp_path))

    assert is_valid is False
    assert any("P:" in error for error in errors)


def test_validate_theme_folder_rejects_invalid_xml(tmp_path):
    """Malformed SVG files are rejected before they reach the board."""
    _write_theme(tmp_path, svg="<svg")

    is_valid, errors = validate_theme_folder(str(tmp_path))

    assert is_valid is False
    assert any("not valid XML" in error for error in errors)


def test_import_theme_from_folder_copies_and_registers(
    qapp, tmp_path, restore_piece_themes
):
    """Importing copies the folder and exposes it as a selectable theme."""
    source = tmp_path / "MixedCaseTheme"
    _write_theme(source, names=_MIXED_CASE_FILES)

    theme_name = import_theme_from_folder(str(source))

    assert theme_name is not None
    assert theme_name in get_piece_theme_names()
    assert (Path(get_user_themes_dir()) / theme_name).is_dir()


def test_duplicate_import_is_rejected(qapp, tmp_path, restore_piece_themes):
    """The same 12 files cannot be imported again under another folder name."""
    first = tmp_path / "Original"
    _write_theme(first)
    first_name = import_theme_from_folder(str(first))
    assert first_name is not None

    duplicate = tmp_path / "RenamedCopy"
    shutil.copytree(first, duplicate)
    (duplicate / "README.txt").write_text("ignored", encoding="utf-8")

    assert find_duplicate_theme(str(duplicate)) == first_name
    assert import_theme_from_folder(str(duplicate)) is None
    assert "RenamedCopy" not in get_piece_theme_names()


def test_duplicate_import_ignores_filename_case(
    qapp, tmp_path, restore_piece_themes
):
    """Short and mixed-case filenames with the same contents are duplicates."""
    first = tmp_path / "Lowercase"
    second = tmp_path / "MixedCase"
    _write_theme(first)
    _write_theme(second, names=_MIXED_CASE_FILES)
    first_name = import_theme_from_folder(str(first))
    assert first_name is not None

    assert find_duplicate_theme(str(second)) == first_name


def test_same_name_with_different_content_is_allowed(
    qapp, tmp_path, restore_piece_themes
):
    """A name collision alone is not a duplicate; contents decide."""
    first = tmp_path / "one" / "Alpha"
    second = tmp_path / "two" / "Alpha"
    _write_theme(first)
    _write_theme(second, svg=_GRADIENT_SVG)

    first_name = import_theme_from_folder(str(first))
    assert find_duplicate_theme(str(second)) is None
    second_name = import_theme_from_folder(str(second))

    assert first_name == "Alpha"
    assert second_name == "Alpha (2)"


def test_duplicate_detection_identifies_standard(qapp, tmp_path):
    """Importing a copy of the built-in artwork matches Standard."""
    folder = tmp_path / "StandardCopy"
    folder.mkdir()
    assets = Path(get_resource_path(str(Path("assets/pieces"))))
    for filename in STANDARD_THEME_FILES.values():
        shutil.copy2(assets / filename, folder / filename)

    assert find_duplicate_theme(str(folder)) == "Standard"


def test_delete_theme_removes_user_theme(qapp, tmp_path, restore_piece_themes):
    """Deleting a user theme removes its folder and registry entry."""
    source = tmp_path / "DeleteMe"
    _write_theme(source)
    theme_name = import_theme_from_folder(str(source))
    assert theme_name is not None

    assert delete_theme(theme_name) is True
    assert theme_name not in get_piece_theme_names()
    assert not (Path(get_user_themes_dir()) / theme_name).exists()


def test_standard_theme_cannot_be_deleted(restore_piece_themes):
    assert delete_theme("Standard") is False
    assert "Standard" in get_piece_theme_names()


def test_piece_theme_card_exposes_delete_only_for_custom_themes(qapp):
    from PyQt6.QtGui import QPixmap

    from src.gui.views.settings.board_pieces_settings import PieceThemeCard

    standard = PieceThemeCard("Standard", QPixmap(10, 10))
    custom = PieceThemeCard("Custom", QPixmap(10, 10))
    requested: list[str] = []
    custom.delete_requested.connect(requested.append)

    assert standard.delete_button is None
    assert custom.delete_button is not None

    custom.delete_button.click()
    assert requested == ["Custom"]
    standard.deleteLater()
    custom.deleteLater()


def test_cached_piece_pixmap_renders_source_svg_bounded(
    qapp, tmp_path, restore_piece_themes
):
    """A 50x50 source renders into a 45x45 pixmap with its gradient intact."""
    from src.gui.board.canvas import cached_piece_pixmap

    source = tmp_path / "MeridaLike"
    _write_theme(source, svg=_GRADIENT_SVG)
    resolved, errors = _resolve_theme_files(source)
    assert errors == []

    restore_piece_themes.PIECE_THEMES["MeridaLike"] = resolved
    restore_piece_themes.clear_theme_cache()

    pixmap = cached_piece_pixmap("MeridaLike", "K", 45, dpr=1.0)

    assert not pixmap.isNull()
    assert pixmap.size() == QSize(45, 45)

    image = pixmap.toImage()
    assert any(
        image.pixelColor(x, y).red() > 200
        for y in range(image.height())
        for x in range(image.width())
    ), "the root-level gradient was not rendered"

    # The source artwork is inset, so the square's outer border stays clear.
    for x in range(image.width()):
        assert image.pixelColor(x, 0).alpha() == 0
        assert image.pixelColor(x, image.height() - 1).alpha() == 0
    for y in range(image.height()):
        assert image.pixelColor(0, y).alpha() == 0
        assert image.pixelColor(image.width() - 1, y).alpha() == 0


def test_piece_theme_preview_draws_pieces(qapp):
    """The settings thumbnail must draw actual pieces over the board colours."""
    from PyQt6.QtGui import QColor

    from src.constants import DEFAULT_BOARD_THEME
    from src.gui.styles import Styles
    from src.gui.views.settings.board_preview import piece_theme_preview

    pixmap = piece_theme_preview("Standard", DEFAULT_BOARD_THEME, size=96)
    image = pixmap.toImage()
    base = QColor(Styles.get_board_colors(DEFAULT_BOARD_THEME)["light"]).rgb()

    assert any(
        image.pixelColor(x, y).rgb() != base
        for y in range(48)
        for x in range(48)
    ), "the preview board was drawn without its pieces"


def test_board_theme_preview_draws_pieces(qapp):
    """The large settings preview paints pieces over its board squares."""
    from PyQt6.QtGui import QColor

    from src.constants import DEFAULT_BOARD_THEME
    from src.gui.styles import Styles
    from src.gui.views.settings.board_preview import BoardThemePreview

    preview = BoardThemePreview()
    preview.resize(220, 220)
    image = preview.grab().toImage()
    base = QColor(Styles.get_board_colors(DEFAULT_BOARD_THEME)["light"]).rgb()

    assert any(
        image.pixelColor(x, y).rgb() != base
        for y in range(55)
        for x in range(55)
    ), "the large preview board was drawn without its pieces"
    preview.deleteLater()


def test_scan_user_themes_restores_standard(restore_piece_themes):
    """Scanning never removes the built-in theme."""
    scan_user_themes()

    assert "Standard" in get_piece_theme_names()
    clear_theme_cache()
