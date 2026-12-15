"""
Display metadata for tactical motifs.

One source of truth for the motif label, icon, tooltip and colour attribute,
shared by the metrics card and the per-game Tactics tab.

Zero business logic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from src.gui.theme.typography import TextTone
from src.i18n import tr


@dataclass(frozen=True)
class MotifMeta:
    """Presentation metadata for one motif."""

    label: str
    icon: str
    description: str
    color_attr: str


@dataclass(frozen=True)
class _MotifSpec:
    icon: str
    color_attr: str
    label: Callable[[], str]
    description: Callable[[], str]

    def resolve(self) -> MotifMeta:
        return MotifMeta(
            self.label(),
            self.icon,
            self.description(),
            self.color_attr,
        )


_MOTIF_SPECS: dict[str, _MotifSpec] = {
    "hanging_piece": _MotifSpec(
        "exclamation-triangle",
        "COLOR_BLUNDER",
        lambda: tr("stats.motif.hanging_piece.name"),
        lambda: tr("stats.motif.hanging_piece.description"),
    ),
    "fork": _MotifSpec(
        "code-branch",
        "COLOR_BEST",
        lambda: tr("stats.motif.fork.name"),
        lambda: tr("stats.motif.fork.description"),
    ),
    "pin": _MotifSpec(
        "thumbtack",
        "COLOR_BOOK",
        lambda: tr("stats.motif.pin.name"),
        lambda: tr("stats.motif.pin.description"),
    ),
    "skewer": _MotifSpec(
        "arrows-alt-v",
        "COLOR_GREAT",
        lambda: tr("stats.motif.skewer.name"),
        lambda: tr("stats.motif.skewer.description"),
    ),
    "discovered_attack": _MotifSpec(
        "eye",
        "COLOR_GOOD",
        lambda: tr("stats.motif.discovered_attack.name"),
        lambda: tr("stats.motif.discovered_attack.description"),
    ),
    "discovered_check": _MotifSpec(
        "bullseye",
        "COLOR_BEST",
        lambda: tr("stats.motif.discovered_check.name"),
        lambda: tr("stats.motif.discovered_check.description"),
    ),
    "double_check": _MotifSpec(
        "crosshairs",
        "COLOR_BEST",
        lambda: tr("stats.motif.double_check.name"),
        lambda: tr("stats.motif.double_check.description"),
    ),
    "removal_of_defender": _MotifSpec(
        "user-slash",
        "COLOR_GREAT",
        lambda: tr("stats.motif.removal_of_defender.name"),
        lambda: tr("stats.motif.removal_of_defender.description"),
    ),
    "trapped_piece": _MotifSpec(
        "lock",
        "COLOR_ACCENT",
        lambda: tr("stats.motif.trapped_piece.name"),
        lambda: tr("stats.motif.trapped_piece.description"),
    ),
    "sacrifice": _MotifSpec(
        "gem",
        "COLOR_ACCENT",
        lambda: tr("stats.motif.sacrifice.name"),
        lambda: tr("stats.motif.sacrifice.description"),
    ),
    "promotion": _MotifSpec(
        "arrow-up",
        "COLOR_GOOD",
        lambda: tr("stats.motif.promotion.name"),
        lambda: tr("stats.motif.promotion.description"),
    ),
    "back_rank_mate": _MotifSpec(
        "chess-rook",
        "COLOR_TEXT_SECONDARY",
        lambda: tr("stats.motif.back_rank_mate.name"),
        lambda: tr("stats.motif.back_rank_mate.description"),
    ),
    "smothered_mate": _MotifSpec(
        "chess-knight",
        "COLOR_BOOK",
        lambda: tr("stats.motif.smothered_mate.name"),
        lambda: tr("stats.motif.smothered_mate.description"),
    ),
    "morphy_mate": _MotifSpec(
        "chess-bishop",
        "COLOR_TEXT_SECONDARY",
        lambda: tr("stats.motif.morphy_mate.name"),
        lambda: tr("stats.motif.morphy_mate.description"),
    ),
    "opera_mate": _MotifSpec(
        "chess-rook",
        "COLOR_TEXT_SECONDARY",
        lambda: tr("stats.motif.opera_mate.name"),
        lambda: tr("stats.motif.opera_mate.description"),
    ),
    "boden_mate": _MotifSpec(
        "chess-bishop",
        "COLOR_TEXT_SECONDARY",
        lambda: tr("stats.motif.boden_mate.name"),
        lambda: tr("stats.motif.boden_mate.description"),
    ),
}

# Hanging pieces have their own piece-safety card and are not tactical patterns.
TACTICAL_MOTIF_KEYS: tuple[str, ...] = tuple(
    key for key in _MOTIF_SPECS if key != "hanging_piece"
)

_DEFAULT_SPEC = _MotifSpec(
    "chess",
    "COLOR_ACCENT",
    lambda: tr("stats.motif.default.name"),
    lambda: tr("stats.motif.default.description"),
)

_CLASSIFICATION_LABELS: dict[str, Callable[[], str]] = {
    "brilliant": lambda: tr("classification.brilliant.name"),
    "great": lambda: tr("classification.great.name"),
    "best": lambda: tr("classification.best.name"),
    "excellent": lambda: tr("classification.excellent.name"),
    "good": lambda: tr("classification.good.name"),
    "book": lambda: tr("classification.book.name"),
    "inaccuracy": lambda: tr("classification.inaccuracy.name"),
    "mistake": lambda: tr("classification.mistake.name"),
    "miss": lambda: tr("classification.miss.name"),
    "blunder": lambda: tr("classification.blunder.name"),
}

_COLOR_LABELS: dict[str, Callable[[], str]] = {
    "white": lambda: tr("stats.color.white"),
    "black": lambda: tr("stats.color.black"),
}

_PIECE_SINGULAR_LABELS: dict[str, Callable[[], str]] = {
    "pawn": lambda: tr("stats.piece.pawn.singular"),
    "knight": lambda: tr("stats.piece.knight.singular"),
    "bishop": lambda: tr("stats.piece.bishop.singular"),
    "rook": lambda: tr("stats.piece.rook.singular"),
    "queen": lambda: tr("stats.piece.queen.singular"),
    "king": lambda: tr("stats.piece.king.singular"),
}

_PIECE_PLURAL_LABELS: dict[str, Callable[[], str]] = {
    "pawn": lambda: tr("stats.piece.pawn.plural"),
    "knight": lambda: tr("stats.piece.knight.plural"),
    "bishop": lambda: tr("stats.piece.bishop.plural"),
    "rook": lambda: tr("stats.piece.rook.plural"),
    "queen": lambda: tr("stats.piece.queen.plural"),
    "king": lambda: tr("stats.piece.king.plural"),
}


def motif_meta(motif: str) -> MotifMeta:
    """Metadata for ``motif`` with a safe fallback."""
    return _MOTIF_SPECS.get(motif, _DEFAULT_SPEC).resolve()


def classification_label(classification: str) -> str:
    """Localized display name for a move classification key."""
    builder = _CLASSIFICATION_LABELS.get(classification.strip().lower())
    return builder() if builder is not None else classification


def color_label(color: str) -> str:
    """Localized player color name ('White' / 'Black')."""
    key = color.strip().lower()
    builder = _COLOR_LABELS.get(key)
    return builder() if builder is not None else color.capitalize()


def piece_label(piece: str, *, plural: bool = False) -> str:
    """Localized chess piece name."""
    key = piece.strip().lower()
    table = _PIECE_PLURAL_LABELS if plural else _PIECE_SINGULAR_LABELS
    builder = table.get(key)
    if builder is not None:
        return builder()
    return f"{key.capitalize()}s" if plural else key.capitalize()


def classification_tone(classification: str) -> TextTone:
    """Semantic text tone for a move classification."""
    try:
        return TextTone(classification.lower())
    except ValueError:
        return TextTone.PRIMARY


__all__ = [
    "TACTICAL_MOTIF_KEYS",
    "MotifMeta",
    "classification_label",
    "classification_tone",
    "color_label",
    "motif_meta",
    "piece_label",
]
