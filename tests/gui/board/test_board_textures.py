# SPDX-License-Identifier: GPL-3.0-only
"""Tests for procedural board surface textures across board surfaces."""

from __future__ import annotations

import chess
import pytest

from src.constants import (
    DEFAULT_BOARD_TEXTURE,
    DEFAULT_BOARD_TEXTURE_STRENGTH,
)
from src.gui.board import textures
from src.gui.board.board import Board, BoardConfig
from src.gui.board.mini_board import MiniBoardConfig, render_mini_board_pixmap
from src.gui.board.textures import (
    BoardTextureSpec,
    get_board_textures,
    normalize_board_texture,
    normalize_board_texture_strength,
    register_board_texture,
    texture_tile_pixmap,
)


@pytest.mark.parametrize("texture", get_board_textures())
def test_texture_tiles_render_and_normalize(qapp, texture: str) -> None:
    assert normalize_board_texture(texture) == texture
    tile = texture_tile_pixmap(texture)
    if texture == DEFAULT_BOARD_TEXTURE:
        assert tile.isNull()
    else:
        assert not tile.isNull()
        assert tile.width() == 128
        assert not texture_tile_pixmap(texture, rotated=True).isNull()


def test_unknown_texture_falls_back_to_plain() -> None:
    assert normalize_board_texture("UnknownTexture") == DEFAULT_BOARD_TEXTURE
    assert normalize_board_texture_strength(None) == DEFAULT_BOARD_TEXTURE_STRENGTH
    assert normalize_board_texture_strength(-20) == 0
    assert normalize_board_texture_strength(150) == 100


def test_custom_texture_can_be_registered_in_one_place(qapp, monkeypatch) -> None:
    monkeypatch.setattr(textures, "_REGISTRY", dict(textures._REGISTRY))
    spec = register_board_texture(
        BoardTextureSpec(
            "Felt",
            "Woven tournament baize",
            generator=lambda n: [0.25 if (i % 2) else -0.25 for i in range(n * n)],
        )
    )

    assert spec.name in get_board_textures()
    assert normalize_board_texture("Felt") == "Felt"
    tile = texture_tile_pixmap("Felt")
    assert not tile.isNull()
    assert tile.width() == 128


def test_textured_board_differs_from_plain_and_provides_slide_mask(qapp) -> None:
    plain_board = Board(BoardConfig(board_theme="Brown", board_texture="Plain"))
    wood_board = Board(BoardConfig(board_theme="Brown", board_texture="Wood"))
    plain_board.resize(390, 390)
    wood_board.resize(390, 390)
    plain_board._enforce_square_board()
    wood_board._enforce_square_board()

    plain_img = plain_board.svg_widget.grab().toImage()
    wood_img = wood_board.svg_widget.grab().toImage()
    mask = wood_board.svg_widget.square_background_pixmap(chess.E4)

    assert not mask.isNull()
    assert plain_img != wood_img


def test_mini_board_cache_separates_board_textures_and_strengths(qapp) -> None:
    plain_img = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(size=80, board_theme="Brown", board_texture="Plain"),
    ).toImage()
    zero_strength_img = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(
            size=80,
            board_theme="Brown",
            board_texture="Rock",
            board_texture_strength=0,
        ),
    ).toImage()
    subtle_img = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(
            size=80,
            board_theme="Brown",
            board_texture="Rock",
            board_texture_strength=25,
        ),
    ).toImage()
    strong_img = render_mini_board_pixmap(
        chess.STARTING_FEN,
        MiniBoardConfig(
            size=80,
            board_theme="Brown",
            board_texture="Rock",
            board_texture_strength=100,
        ),
    ).toImage()

    assert zero_strength_img == plain_img
    assert subtle_img != plain_img
    assert strong_img != subtle_img
