# SPDX-License-Identifier: GPL-3.0-only
"""Procedural monochrome board surface textures and square painter."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPixmap, QPixmapCache, QTransform

from src.constants import DEFAULT_BOARD_TEXTURE, DEFAULT_BOARD_TEXTURE_STRENGTH

_TILE_SIZE = 128

TextureGenerator = Callable[[int], list[float]]


@dataclass(frozen=True)
class BoardTextureSpec:
    """Declarative specification for one board surface texture."""

    name: str
    description: str
    generator: TextureGenerator | None = None
    alternate_orientation: bool = False
    edge_bevel: bool = True
    light_alpha: int = 45
    dark_alpha: int = 60


_REGISTRY: dict[str, BoardTextureSpec] = {}


def register_board_texture(spec: BoardTextureSpec) -> BoardTextureSpec:
    """Register (or replace) a board texture by name in a single place."""
    _REGISTRY[spec.name] = spec
    return spec


def get_board_textures() -> tuple[str, ...]:
    """Return registered texture names in display order."""
    return tuple(_REGISTRY.keys())


def get_board_texture_spec(name: str | None) -> BoardTextureSpec:
    """Return the spec for *name*, falling back to the default Plain spec."""
    if name in _REGISTRY:
        return _REGISTRY[str(name)]
    return _REGISTRY[DEFAULT_BOARD_TEXTURE]


def normalize_board_texture(name: str | None) -> str:
    """Return a canonical registered texture name, defaulting to Plain."""
    return get_board_texture_spec(name).name


def normalize_board_texture_strength(strength: int | float | None) -> int:
    """Clamp board texture strength to [0, 100]."""
    if strength is None:
        return DEFAULT_BOARD_TEXTURE_STRENGTH
    try:
        return max(0, min(100, int(round(float(strength)))))
    except (TypeError, ValueError):
        return DEFAULT_BOARD_TEXTURE_STRENGTH


def _hash_unit(ix: int, iy: int, seed: int) -> float:
    """Fast deterministic hash in [0.0, 1.0]."""
    h = (ix * 374761393 + iy * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
    h ^= h >> 16
    return h / 4294967295.0


def _periodic_noise_grid(
    period_x: int, period_y: int, seed: int, tile_size: int = _TILE_SIZE
) -> list[float]:
    """Precompute a seamless periodic bilinear-interpolated grid over *tile_size*."""
    mask_x = period_x - 1
    mask_y = period_y - 1
    lattice = [
        [_hash_unit(gx, gy, seed) for gx in range(period_x)]
        for gy in range(period_y)
    ]

    sx_lut = []
    for x in range(tile_size):
        fx = (x * period_x) / tile_size
        x0 = int(fx)
        tx = fx - x0
        tx = tx * tx * (3.0 - 2.0 * tx)
        sx_lut.append((x0 & mask_x, (x0 + 1) & mask_x, tx))

    sy_lut = []
    for y in range(tile_size):
        fy = (y * period_y) / tile_size
        y0 = int(fy)
        ty = fy - y0
        ty = ty * ty * (3.0 - 2.0 * ty)
        sy_lut.append((y0 & mask_y, (y0 + 1) & mask_y, ty))

    out = [0.0] * (tile_size * tile_size)
    idx = 0
    for y0, y1, ty in sy_lut:
        row0 = lattice[y0]
        row1 = lattice[y1]
        for x0, x1, tx in sx_lut:
            v00 = row0[x0]
            v10 = row0[x1]
            v01 = row1[x0]
            v11 = row1[x1]
            top = v00 + (v10 - v00) * tx
            bottom = v01 + (v11 - v01) * tx
            out[idx] = (top + (bottom - top) * ty) * 2.0 - 1.0
            idx += 1
    return out


def _generate_wood(n: int) -> list[float]:
    warp = _periodic_noise_grid(2, 4, 11, n)
    wobble = _periodic_noise_grid(8, 8, 23, n)
    fiber = _periodic_noise_grid(4, 64, 29, n)
    pores = _periodic_noise_grid(16, 64, 47, n)
    values = [0.0] * (n * n)
    for y in range(n):
        for x in range(n):
            i = y * n + x
            u = y / n * 6.0 + 0.9 * warp[i] + 0.15 * wobble[i]
            ring = (u % 1.0) ** 3
            val = 0.35 - 1.1 * ring + 0.35 * fiber[i]
            if pores[i] < -0.45:
                val -= 0.35
            values[i] = val
    return values


def _generate_rock(n: int) -> list[float]:
    big = _periodic_noise_grid(4, 4, 101, n)
    mid = _periodic_noise_grid(16, 16, 203, n)
    jit = _periodic_noise_grid(16, 16, 307, n)
    cells = 4
    size = n / cells
    points = [
        (
            (cx + _hash_unit(cx, cy, 331)) * size,
            (cy + _hash_unit(cx, cy, 337)) * size,
        )
        for cy in range(cells)
        for cx in range(cells)
    ]
    values = [0.0] * (n * n)
    for y in range(n):
        for x in range(n):
            i = y * n + x
            px = x + 5.0 * jit[i]
            py = y + 5.0 * mid[i]
            d1 = d2 = 1e9
            for qx, qy in points:
                dx = abs(px - qx) % n
                dy = abs(py - qy) % n
                d = math.hypot(min(dx, n - dx), min(dy, n - dy))
                if d < d1:
                    d1, d2 = d, d1
                elif d < d2:
                    d2 = d
            val = 0.55 * big[i] + 0.35 * mid[i]
            speck = _hash_unit(x // 2, y // 2, 409)
            if speck > 0.90:
                val += 0.6
            elif speck < 0.12:
                val -= 0.6
            if d2 - d1 < 1.6 and big[i] < 0.25:
                val -= 0.8
            values[i] = val
    return values


def _generate_steel(n: int) -> list[float]:
    two_pi = 2.0 * math.pi
    streak = _periodic_noise_grid(2, 128, 503, n)
    fine = _periodic_noise_grid(16, 128, 607, n)
    values = [0.0] * (n * n)
    for y in range(n):
        line = _hash_unit(0, y, 709) * 2.0 - 1.0
        for x in range(n):
            i = y * n + x
            sheen = math.sin((x + y) / n * two_pi)
            values[i] = 0.45 * line + 0.35 * streak[i] + 0.25 * fine[i] + 0.4 * sheen
    return values


def _generate_marble(n: int) -> list[float]:
    warp_a = _periodic_noise_grid(4, 4, 809, n)
    warp_b = _periodic_noise_grid(16, 16, 907, n)
    cloud = _periodic_noise_grid(4, 4, 1009, n)
    values = [0.0] * (n * n)
    for y in range(n):
        for x in range(n):
            i = y * n + x
            p1 = (x + y) / n * math.pi + 2.6 * warp_a[i] + 0.15 * warp_b[i]
            p2 = (x - 2 * y) / n * math.pi - 2.2 * cloud[i] + 0.25 * warp_b[i]
            main = (1.0 - abs(math.sin(p1))) ** 8
            thin = (1.0 - abs(math.sin(p2))) ** 14
            values[i] = 0.3 * cloud[i] + 0.15 - 1.2 * main - 0.6 * thin
    return values


def _generate_tile_samples(
    spec: BoardTextureSpec,
) -> list[tuple[int, int, int, int]]:
    """Convert *spec*'s signed grain field into RGBA samples for a tile."""
    if spec.generator is None:
        return []
    values = spec.generator(_TILE_SIZE)
    rgba: list[tuple[int, int, int, int]] = []
    for raw in values:
        val = max(-1.0, min(1.0, raw))
        if val >= 0.0:
            rgba.append((255, 255, 255, round(val * spec.light_alpha)))
        else:
            rgba.append((0, 0, 0, round(-val * spec.dark_alpha)))
    return rgba


def texture_tile_pixmap(texture: str, *, rotated: bool = False) -> QPixmap:
    """Return a cached seamless RGBA texture overlay tile."""
    spec = get_board_texture_spec(texture)
    if spec.generator is None:
        return QPixmap()

    key = f"board-texture-v2|{spec.name}|{int(rotated)}"
    cached = QPixmapCache.find(key)
    if cached is not None and not cached.isNull():
        return cached

    base_key = f"board-texture-v2|{spec.name}|0"
    base_pixmap = QPixmapCache.find(base_key) if rotated else None
    if base_pixmap is None or base_pixmap.isNull():
        buf = bytearray(_TILE_SIZE * _TILE_SIZE * 4)
        for i, (r, g, b, a) in enumerate(_generate_tile_samples(spec)):
            off = i * 4
            buf[off] = r
            buf[off + 1] = g
            buf[off + 2] = b
            buf[off + 3] = a
        image = QImage(
            bytes(buf),
            _TILE_SIZE,
            _TILE_SIZE,
            _TILE_SIZE * 4,
            QImage.Format.Format_RGBA8888,
        ).copy()
        base_pixmap = QPixmap.fromImage(image)
        if not base_pixmap.isNull():
            QPixmapCache.insert(base_key, base_pixmap)

    if not rotated or base_pixmap.isNull():
        return base_pixmap

    rotated_pixmap = base_pixmap.transformed(
        QTransform().rotate(90), Qt.TransformationMode.FastTransformation
    )
    if not rotated_pixmap.isNull():
        QPixmapCache.insert(key, rotated_pixmap)
    return rotated_pixmap


def paint_board_square(
    painter: QPainter,
    rect: QRectF,
    base_color: QColor | str,
    file_idx: int,
    rank_idx: int,
    texture: str | None,
    strength: int | float | None = DEFAULT_BOARD_TEXTURE_STRENGTH,
) -> None:
    """Fill one board square and overlay the active surface texture."""
    color = base_color if isinstance(base_color, QColor) else QColor(base_color)
    painter.fillRect(rect, color)

    spec = get_board_texture_spec(texture)
    resolved_strength = normalize_board_texture_strength(strength)
    if spec.generator is None or resolved_strength <= 0:
        return

    opacity = resolved_strength / 100.0
    rotated = spec.alternate_orientation and ((file_idx + rank_idx) & 1) == 0
    tile = texture_tile_pixmap(spec.name, rotated=rotated)
    if not tile.isNull():
        ox = (file_idx * 47 + rank_idx * 83) % _TILE_SIZE
        oy = (file_idx * 61 + rank_idx * 29) % _TILE_SIZE
        painter.save()
        painter.setClipRect(rect)
        painter.setOpacity(opacity)
        painter.drawTiledPixmap(rect, tile, QPointF(ox, oy))
        painter.restore()

    # Crisp subtle edge bevel gives larger squares carved physical depth.
    if spec.edge_bevel and rect.width() >= 16.0 and rect.height() >= 16.0:
        hi_alpha = round(14 * opacity)
        lo_alpha = round(18 * opacity)
        if hi_alpha > 0 or lo_alpha > 0:
            painter.save()
            inset = rect.adjusted(0.5, 0.5, -0.5, -0.5)
            painter.setPen(QPen(QColor(255, 255, 255, hi_alpha), 1.0))
            painter.drawLine(inset.bottomLeft(), inset.topLeft())
            painter.drawLine(inset.topLeft(), inset.topRight())
            painter.setPen(QPen(QColor(0, 0, 0, lo_alpha), 1.0))
            painter.drawLine(inset.topRight(), inset.bottomRight())
            painter.drawLine(inset.bottomRight(), inset.bottomLeft())
            painter.restore()


for _builtin in (
    BoardTextureSpec("Plain", "Smooth flat square colour", edge_bevel=False),
    BoardTextureSpec(
        "Wood",
        "Parquet hardwood grain",
        generator=_generate_wood,
        alternate_orientation=True,
    ),
    BoardTextureSpec(
        "Rock",
        "Speckled stone with cracks",
        generator=_generate_rock,
    ),
    BoardTextureSpec(
        "Steel",
        "Fine brushed metallic finish",
        generator=_generate_steel,
    ),
    BoardTextureSpec(
        "Marble",
        "Veined stone polish",
        generator=_generate_marble,
    ),
):
    register_board_texture(_builtin)
