# SPDX-License-Identifier: GPL-3.0-only
"""Compact Stockfish performance preset selector for Analysis settings."""

from __future__ import annotations

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.config.analysis_presets import (
    CUSTOM_PRESET,
    PRESET_BY_KEY,
    PRESETS,
    spec_items,
)
from src.gui.components import (
    Card,
    CardGroup,
    CardSelectionIndicator,
    CardSize,
    CardVariant,
    IconLabel,
    Label,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.i18n import tr

_TINT_TONES = {
    "green": TextTone.RESULT_WIN,
    "amber": TextTone.ENGINE_BUSY,
    "violet": TextTone.BRILLIANT,
}
_TINT_COLOR_ATTRS = {
    "green": "COLOR_RESULT_WIN",
    "amber": "COLOR_ENGINE_BUSY",
    "violet": "COLOR_BRILLIANT",
}


def _tint_color(tint: str) -> str:
    return getattr(Styles, _TINT_COLOR_ATTRS[tint])


_ARROW_KEYS = (
    Qt.Key.Key_Left,
    Qt.Key.Key_Up,
    Qt.Key.Key_Right,
    Qt.Key.Key_Down,
)


class _PresetMeter(QWidget):
    """Three compact dots showing relative analysis strength."""

    def __init__(self, level: int, color: str, parent=None):
        super().__init__(parent)
        self._level = max(0, min(3, int(level)))
        self._color = color
        self.setFixedSize(31, 10)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_color(self, color: str) -> None:
        self._color = color
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for index in range(3):
            painter.setBrush(
                QColor(self._color if index < self._level else Styles.COLOR_BORDER)
            )
            painter.drawRoundedRect(QRectF(2 + index * 9, 2, 6, 6), 3, 3)
        painter.end()


class AnalysisPresetCard(Card):
    """One selectable preset card."""

    def __init__(self, preset, parent=None):
        tint = _tint_color(preset.tint)
        details = "\n".join(
            f"{label}: {value}" for label, value in spec_items(preset.key)
        )
        super().__init__(
            card_id=preset.key,
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(14, 12),
            spacing=6,
            radius=10,
            clickable=True,
            selectable=True,
            selection_indicator=CardSelectionIndicator.RING,
            selection_color=tint,
            min_height=72,
            max_width=220,
            tooltip=tr(
                "settings.analysis_preset.card_tooltip",
                title=preset.title,
                details=details,
            ),
            accessible_name=tr(
                "settings.analysis_preset.card_a11y",
                title=preset.title,
            ),
            object_name="AnalysisPresetCard",
            parent=parent,
        )
        self.preset = preset
        self._group: CardGroup | None = None
        self._tint_name = preset.tint
        self._tint = tint
        self.setProperty("presetTint", preset.tint)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self._base_description = f"{preset.tagline}. {details.replace(chr(10), '. ')}."
        self.setAccessibleDescription(self._base_description)

        layout = self.body_layout
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        icon = IconLabel(
            preset.icon,
            size=20,
            tone=_TINT_TONES[preset.tint],
            parent=self,
        )
        title = Label(
            preset.title,
            role=TextRole.BODY_LARGE,
            weight=700,
            parent=self,
        )
        header.addWidget(icon)
        header.addWidget(title)
        if preset.key == "light":
            default_badge = Label(
                tr("settings.analysis_preset.default_badge"),
                role=TextRole.MICRO_STRONG,
                tone=TextTone.ACCENT,
                parent=self,
            )
            default_badge.setObjectName("PresetDefaultBadge")
            default_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            header.addWidget(default_badge)
        header.addStretch(1)
        self.check = IconLabel(
            "check-circle",
            size=18,
            tone=_TINT_TONES[preset.tint],
            parent=self,
        )
        self.check.setVisible(False)
        header.addWidget(self.check)
        layout.addLayout(header)

        tagline_row = QHBoxLayout()
        tagline_row.setContentsMargins(0, 0, 0, 0)
        tagline_row.setSpacing(8)
        self.tagline_label = Label(
            preset.tagline,
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            parent=self,
        )
        tagline_row.addWidget(self.tagline_label)
        tagline_row.addStretch(1)
        self.meter = _PresetMeter(preset.strength, self._tint, self)
        tagline_row.addWidget(self.meter)
        layout.addLayout(tagline_row)

        for child in self.findChildren(QWidget):
            child.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def set_group(self, group: CardGroup) -> None:
        self._group = group

    def _on_selected_changed(self, selected: bool) -> None:
        self._sync_selected(selected)

    def _sync_selected(self, checked: bool) -> None:
        self.check.setVisible(bool(checked))
        description = self._base_description
        if checked:
            description = tr(
                "settings.analysis_preset.selected_description",
                description=description,
            )
        self.setAccessibleDescription(description)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt override
        key = event.key()
        if key in _ARROW_KEYS and self._group is not None:
            cards = self._group.cards()
            if self in cards:
                step = -1 if key in (Qt.Key.Key_Left, Qt.Key.Key_Up) else 1
                target = cards[(cards.index(self) + step) % len(cards)]
                target.setFocus()
                target.click()
                event.accept()
                return
        super().keyPressEvent(event)

    def refresh_styles(self) -> None:
        super().refresh_styles()
        if not hasattr(self, "_tint_name"):
            return
        self._tint = _tint_color(self._tint_name)
        self.set_selection_color(self._tint)
        self.meter.set_color(self._tint)

    def sizeHint(self):  # noqa: N802 - Qt override
        layout = self.layout()
        hint = layout.sizeHint() if layout is not None else super().sizeHint()
        return hint.expandedTo(QSize(220, 72))

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        return QSize(200, 72)


class AnalysisPresetSettings(QGroupBox):
    """Three compact performance presets with a custom-state indicator."""

    preset_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(tr("settings.analysis_preset.title"), parent)
        self.setProperty("settingsCard", True)
        self._cards: dict[str, AnalysisPresetCard] = {}
        self._group = CardGroup(mode="single", parent=self)
        self._group.card_clicked.connect(self._on_card_clicked)
        self._setup_ui()

    def _setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(10)

        description = Label(
            tr("settings.analysis_preset.description"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
            parent=self,
        )
        outer.addWidget(description)

        cards = QHBoxLayout()
        cards.setContentsMargins(0, 0, 0, 0)
        cards.setSpacing(10)
        for preset in PRESETS:
            card = AnalysisPresetCard(preset, self)
            card.set_group(self._group)
            self._group.add_card(card, preset.key)
            self._cards[preset.key] = card
            cards.addWidget(card, 1)
        cards.addStretch(1)
        outer.addLayout(cards)

        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)
        self.custom_badge = Label(
            tr("settings.analysis_preset.custom_badge"),
            role=TextRole.MICRO_STRONG,
            tone=TextTone.ACCENT,
            parent=self,
        )
        self.custom_badge.setObjectName("PresetCustomBadge")
        self.status_label = Label(
            tr("settings.analysis_preset.custom_status"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            parent=self,
        )
        status_row.addWidget(self.custom_badge)
        status_row.addWidget(self.status_label)
        status_row.addStretch(1)
        outer.addLayout(status_row)

        self.set_preset("light")

    def _on_card_clicked(self, key: str) -> None:
        if key in self._cards:
            self.preset_selected.emit(key)

    def set_preset(self, key: str) -> None:
        key = str(key)
        if key not in PRESET_BY_KEY:
            key = CUSTOM_PRESET

        if key == CUSTOM_PRESET:
            self._group.clear_selection(emit=False)
            for card in self._cards.values():
                card.clearFocus()
            self.custom_badge.setVisible(True)
            self.status_label.setVisible(True)
            return

        self._group.set_selected_ids([key], emit=False)
        self.custom_badge.setVisible(False)
        self.status_label.setVisible(False)

    def current_preset(self) -> str:
        for key, card in self._cards.items():
            if card.isChecked():
                return key
        return CUSTOM_PRESET

    def refresh_styles(self) -> None:
        for card in self._cards.values():
            card.refresh_styles()


__all__ = ["AnalysisPresetSettings"]
