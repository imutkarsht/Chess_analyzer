# SPDX-License-Identifier: GPL-3.0-only
"""Shared mini-board rendering and geometry."""

from pathlib import Path

import chess
import pytest
from PyQt6.QtGui import QImage

from src.gui.board import (
    MiniBoardConfig,
    MiniBoardWidget,
    render_mini_board_pixmap,
)
from src.gui.board.piece_themes import SHORT_THEME_FILES

_AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


def _image(fen: str, **config) -> QImage:
    return render_mini_board_pixmap(
        fen, MiniBoardConfig(size=72, **config)
    ).toImage()


def test_last_move_highlight_and_orientation_change_the_render(qapp):
    plain = _image(_AFTER_E4)
    highlighted = _image(_AFTER_E4, last_move_uci="e2e4")
    flipped = _image(
        _AFTER_E4,
        last_move_uci="e2e4",
        orientation=chess.BLACK,
    )

    assert not plain.isNull()
    assert plain.size().width() == 72
    assert highlighted != plain
    assert flipped != highlighted


def test_pre_move_fen_advances_to_the_same_position(qapp):
    advanced = _image(
        chess.STARTING_FEN,
        last_move_uci="e2e4",
        fen_before_move=True,
    )
    final = _image(_AFTER_E4, last_move_uci="e2e4")

    assert advanced == final


def test_mini_board_renders_at_the_requested_device_pixel_ratio(qapp):
    pixmap = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(size=72),
        dpr=2.0,
    )

    assert pixmap.devicePixelRatio() == 2.0
    assert pixmap.width() == 144
    assert pixmap.height() == 144
    assert pixmap.width() / pixmap.devicePixelRatio() == 72

    image = pixmap.toImage()
    assert any(
        image.pixelColor(x, y).alpha() > 0
        for y in range(130, 144)
        for x in range(130, 144)
    ), "the doubled-DPR render only covered the top-left quadrant"


def test_invalid_fen_returns_a_null_pixmap(qapp):
    pixmap = render_mini_board_pixmap("not a fen")

    assert pixmap.isNull()


def test_chess960_position_renders(qapp):
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w HAha - 0 1"

    pixmap = render_mini_board_pixmap(
        fen, MiniBoardConfig(size=72, chess960=True)
    )

    assert not pixmap.isNull()


def test_widget_geometry_includes_padding_and_border(qapp, qtbot):
    widget = MiniBoardWidget(
        chess.STARTING_FEN,
        MiniBoardConfig(size=100, padding=1, border_width=1),
    )
    qtbot.addWidget(widget)

    assert widget.width() == 104
    assert widget.height() == 104

    widget.set_config(
        MiniBoardConfig(size=80, show_border=False, border_radius=0)
    )
    assert widget.width() == 80
    assert widget.config.size == 80


def test_widget_label_geometry_does_not_double_count_border(qapp, qtbot):
    widget = MiniBoardWidget(
        chess.STARTING_FEN,
        MiniBoardConfig(size=100, padding=0, border_width=1),
    )
    qtbot.addWidget(widget)
    widget.show()
    qapp.processEvents()

    assert widget.size().width() == 102
    assert widget._label.geometry().x() == 1
    assert widget._label.geometry().y() == 1
    assert widget._label.size().width() == 100


@pytest.fixture
def red_piece_theme(tmp_path: Path):
    """Register a synthetic all-red theme and restore the registry afterwards."""
    from src.gui.board import piece_themes

    folder = tmp_path / "RedPieces"
    folder.mkdir()
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 45 45">'
        '<rect x="5" y="5" width="35" height="35" fill="#ff0000"/>'
        "</svg>"
    )
    for filename in SHORT_THEME_FILES.values():
        (folder / filename).write_text(svg, encoding="utf-8")

    resolved, errors = piece_themes._resolve_theme_files(folder)
    assert errors == []

    original = dict(piece_themes.PIECE_THEMES)
    piece_themes.PIECE_THEMES["RedPieces"] = resolved
    piece_themes.clear_theme_cache()
    yield "RedPieces"
    piece_themes.PIECE_THEMES.clear()
    piece_themes.PIECE_THEMES.update(original)
    piece_themes.clear_theme_cache()


def test_mini_board_uses_requested_piece_theme(qapp, red_piece_theme):
    image = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(size=72, piece_theme=red_piece_theme),
    ).toImage()

    assert any(
        image.pixelColor(x, y).red() > 200
        and image.pixelColor(x, y).green() < 80
        for y in range(image.height())
        for x in range(image.width())
    ), "mini board did not use the requested piece theme"


def test_mini_board_defaults_to_the_configured_piece_theme(
    qapp, monkeypatch, red_piece_theme
):
    from types import SimpleNamespace

    from src.constants import DEFAULT_BOARD_THEME
    from src.gui.board import mini_board

    monkeypatch.setattr(
        mini_board,
        "ConfigManager",
        lambda: SimpleNamespace(
            piece_theme=red_piece_theme,
            board_theme=DEFAULT_BOARD_THEME,
        ),
    )
    image = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(size=72),
    ).toImage()

    assert any(
        image.pixelColor(x, y).red() > 200
        and image.pixelColor(x, y).green() < 80
        for y in range(image.height())
        for x in range(image.width())
    ), "mini board ignored the configured piece theme"
