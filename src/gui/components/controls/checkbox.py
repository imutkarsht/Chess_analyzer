# SPDX-License-Identifier: GPL-3.0-only
"""Themed checkbox used across the app.

Four variants cover the app's visual languages:

* ``DEFAULT`` - pill-shaped toggle beside analysis/explorer views
* ``FLAT`` - borderless settings-row checkbox
* ``COMPACT`` - smaller flat checkbox for dense panels and dialogs
* ``SWITCH`` - animated settings switch with a custom-painted track and thumb

The non-switch variants are styled by the global QSS matrix through the
``checkboxVariant`` property. The switch needs custom painting because QSS
cannot animate the thumb between its off and on positions.
"""

from __future__ import annotations

from enum import StrEnum

from PyQt6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    pyqtProperty,
)
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QCheckBox, QSizePolicy, QWidget

from src.gui.styles import Styles
from src.gui.theme import ThemeManager

_SWITCH_TRACK_WIDTH = 38
_SWITCH_TRACK_HEIGHT = 22
_SWITCH_THUMB_SIZE = 18
_SWITCH_INSET = 2
_SWITCH_GAP = 10
_SWITCH_MARGIN = 3
_SWITCH_DURATION_MS = 160


class CheckboxVariant(StrEnum):
    """Visual variants; all share the same checked state."""

    DEFAULT = "default"
    FLAT = "flat"
    COMPACT = "compact"
    SWITCH = "switch"


class Checkbox(QCheckBox):
    """The app's only checkbox; styling and theme refresh live here."""

    def __init__(
        self,
        text: str = "",
        variant: CheckboxVariant | str = CheckboxVariant.DEFAULT,
        *,
        visual_only: bool = False,
        max_width: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(text, parent)
        self._variant = CheckboxVariant(variant)
        self._visual_only = bool(visual_only)
        self._default_size_policy = self.sizePolicy()
        self._switch_position = 1.0 if self.isChecked() else 0.0
        self._keyboard_focus = False
        self._switch_animation = QPropertyAnimation(
            self, b"switchPosition", self
        )
        self._switch_animation.setDuration(_SWITCH_DURATION_MS)
        self._switch_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

        if self._visual_only:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            self.setCursor(Qt.CursorShape.PointingHandCursor)

        if max_width is not None:
            self.setMaximumWidth(max_width)

        self.stateChanged.connect(self._on_switch_state_changed)
        self._apply_variant_policy()

        manager = ThemeManager.instance()
        manager.theme_changed.connect(self._on_theme_changed)
        manager.accent_changed.connect(self._on_theme_changed)
        self.refresh_styles()

    @property
    def variant(self) -> CheckboxVariant:
        return self._variant

    def set_variant(self, variant: CheckboxVariant | str) -> None:
        self._variant = CheckboxVariant(variant)
        self._switch_animation.stop()
        self._switch_position = 1.0 if self.isChecked() else 0.0
        self._apply_variant_policy()
        self.refresh_styles()

    def refresh_styles(self) -> None:
        """Publish the variant property; the global matrix owns the styling."""
        self.setProperty("checkboxVariant", self._variant.value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.updateGeometry()
        self.update()

    def _apply_variant_policy(self) -> None:
        if self._variant is CheckboxVariant.SWITCH:
            self.setSizePolicy(
                QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
            )
        else:
            self.setSizePolicy(self._default_size_policy)
        self.updateGeometry()

    @pyqtProperty(float)
    def switchPosition(self) -> float:
        """Animated thumb position: 0.0 is off, 1.0 is on."""
        return self._switch_position

    @switchPosition.setter
    def switchPosition(self, value: float) -> None:
        self._switch_position = max(0.0, min(1.0, float(value)))
        self.update()

    def _on_switch_state_changed(self, _state: int) -> None:
        self._sync_switch_position()

    def _sync_switch_position(self) -> None:
        if (
            self._variant is not CheckboxVariant.SWITCH
            or not hasattr(self, "_switch_animation")
        ):
            return
        target = 1.0 if self.isChecked() else 0.0
        if (
            self._switch_animation.state()
            == QPropertyAnimation.State.Running
        ):
            end_value = self._switch_animation.endValue()
            if end_value is not None and abs(float(end_value) - target) < 1e-6:
                return
        elif abs(self._switch_position - target) < 1e-6:
            return

        self._switch_animation.stop()
        if not self.isVisible():
            self.switchPosition = target
            return
        self._switch_animation.setStartValue(self._switch_position)
        self._switch_animation.setEndValue(target)
        self._switch_animation.start()

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - Qt override
        super().setChecked(checked)
        self._sync_switch_position()

    def _switch_size_hint(self) -> QSize:
        metrics = self.fontMetrics()
        text_width = metrics.horizontalAdvance(self.text()) if self.text() else 0
        width = _SWITCH_MARGIN * 2 + _SWITCH_TRACK_WIDTH
        if text_width:
            width += _SWITCH_GAP + text_width
        height = max(
            _SWITCH_TRACK_HEIGHT + _SWITCH_MARGIN * 2,
            metrics.height(),
        )
        return QSize(width, height)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        if self._variant is CheckboxVariant.SWITCH:
            return self._switch_size_hint()
        return super().sizeHint()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        if self._variant is CheckboxVariant.SWITCH:
            return self._switch_size_hint()
        return super().minimumSizeHint()

    def hitButton(self, pos) -> bool:  # noqa: N802 - Qt override
        if self._variant is CheckboxVariant.SWITCH:
            return self.rect().contains(pos)
        return super().hitButton(pos)

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._variant is not CheckboxVariant.SWITCH:
            super().paintEvent(event)
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.45)

        height = self.height()
        track = QRectF(
            _SWITCH_MARGIN,
            (height - _SWITCH_TRACK_HEIGHT) / 2,
            _SWITCH_TRACK_WIDTH,
            _SWITCH_TRACK_HEIGHT,
        )
        hovered = self.underMouse()
        off_track = Styles.COLOR_SURFACE_LIGHT
        off_border = (
            Styles.COLOR_ACCENT if hovered else Styles.COLOR_BORDER_LIGHT
        )
        on_track = (
            Styles.COLOR_ACCENT_HOVER
            if hovered or self.isDown()
            else Styles.COLOR_ACCENT
        )
        position = self._switch_position
        track_color = QColor(Styles.blend_hex(off_track, on_track, position))
        border_color = QColor(
            Styles.blend_hex(off_border, on_track, position)
        )

        painter.setPen(QPen(border_color, 1))
        painter.setBrush(track_color)
        painter.drawRoundedRect(
            track.adjusted(0.5, 0.5, -0.5, -0.5),
            _SWITCH_TRACK_HEIGHT / 2,
            _SWITCH_TRACK_HEIGHT / 2,
        )

        if self.hasFocus() and self._keyboard_focus and not self._visual_only:
            focus_pen = QPen(QColor(Styles.COLOR_ACCENT))
            focus_pen.setWidthF(1.5)
            painter.setPen(focus_pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(
                track.adjusted(-2, -2, 2, 2),
                _SWITCH_TRACK_HEIGHT / 2 + 2,
                _SWITCH_TRACK_HEIGHT / 2 + 2,
            )

        travel = (
            _SWITCH_TRACK_WIDTH
            - _SWITCH_THUMB_SIZE
            - _SWITCH_INSET * 2
        )
        thumb = QRectF(
            track.left() + _SWITCH_INSET + travel * position,
            track.top() + _SWITCH_INSET,
            _SWITCH_THUMB_SIZE,
            _SWITCH_THUMB_SIZE,
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 35))
        painter.drawEllipse(thumb.translated(0, 1))

        thumb_border = QColor(
            Styles.rgba(Styles.COLOR_TEXT_PRIMARY, 0.18)
        )
        painter.setPen(QPen(thumb_border, 1))
        painter.setBrush(QColor(Styles.COLOR_SWITCH_THUMB))
        painter.drawEllipse(thumb)

        if self.text():
            text_color = (
                Styles.COLOR_TEXT_PRIMARY
                if self.isEnabled()
                else Styles.COLOR_TEXT_MUTED
            )
            painter.setPen(QColor(text_color))
            text_rect = QRectF(
                track.right() + _SWITCH_GAP,
                0,
                max(0.0, self.width() - track.right() - _SWITCH_GAP),
                height,
            )
            painter.drawText(
                text_rect,
                int(
                    Qt.AlignmentFlag.AlignLeft
                    | Qt.AlignmentFlag.AlignVCenter
                ),
                self.text(),
            )
        painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().enterEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().leaveEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._keyboard_focus = event.reason() in (
            Qt.FocusReason.TabFocusReason,
            Qt.FocusReason.BacktabFocusReason,
            Qt.FocusReason.ShortcutFocusReason,
        )
        super().focusInEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._keyboard_focus = False
        super().focusOutEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._keyboard_focus = False
        super().mousePressEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().mouseReleaseEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if self._variant is CheckboxVariant.SWITCH:
            self.update()

    def _on_theme_changed(self, *_args) -> None:
        self.refresh_styles()


__all__ = ["Checkbox", "CheckboxVariant"]
