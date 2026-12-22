# SPDX-License-Identifier: GPL-3.0-only
"""Modern custom-painted progress bar with smooth Motion-driven transitions.

Supports two variants:
* ``DEFAULT`` — pill-shaped bar with optional contrast-aware centered label
* ``THIN`` — sleek 6px accent capsule for updates, splash screens, and scans

Determinate value changes smoothly interpolate via ``Motion.animate_value``,
active determinate fills carry a subtle shimmer sweep, and indeterminate
(``range=(0, 0)``) mode renders a gliding capsule indicator. All motion stops
automatically when hidden or completed and respects the global motion policy.
"""

from __future__ import annotations

from enum import StrEnum

from PyQt6.QtCore import QAbstractAnimation, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath
from PyQt6.QtWidgets import QProgressBar, QWidget

from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.theme.motion import Motion, MotionPresets


class ProgressBarVariant(StrEnum):
    """Visual variants for the shared progress bar."""

    DEFAULT = "default"
    THIN = "thin"


def _contrast_ink(bg: QColor) -> QColor:
    """Choose crisp white or dark ink for text drawn over *bg*."""
    luminance = (
        0.299 * bg.redF() + 0.587 * bg.greenF() + 0.114 * bg.blueF()
    )
    return QColor(Qt.GlobalColor.black) if luminance > 0.62 else QColor(Qt.GlobalColor.white)


def _accent_gradient(rect: QRectF, accent: QColor) -> QLinearGradient:
    """Build a subtle horizontal gradient from *accent* to a lighter leading edge."""
    gradient = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.top())
    start = accent.darker(108)
    end = accent.lighter(118)
    gradient.setColorAt(0.0, start)
    gradient.setColorAt(1.0, end)
    return gradient


class ProgressBar(QProgressBar):
    """The app's only progress bar; painting, theming, and animation live here."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        variant: ProgressBarVariant | str = ProgressBarVariant.DEFAULT,
        indeterminate: bool = False,
        text_visible: bool | None = None,
    ) -> None:
        super().__init__(parent)
        self._variant = ProgressBarVariant(variant)
        self._display_progress = 0.0
        self._loop_phase = 0.0
        self._value_anim: QAbstractAnimation | None = None
        self._loop_anim: QAbstractAnimation | None = None

        if self._variant is ProgressBarVariant.THIN:
            self.setFixedHeight(6)
        else:
            self.setMinimumHeight(22)
        self.setTextVisible(
            self._variant is not ProgressBarVariant.THIN
            if text_visible is None
            else text_visible
        )
        if indeterminate:
            self.setRange(0, 0)
        else:
            self._display_progress = self._target_progress()

        manager = ThemeManager.instance()
        manager.theme_changed.connect(self._on_theme_changed)
        manager.accent_changed.connect(self._on_theme_changed)
        self.destroyed.connect(self._stop_all_animations)
        self.refresh_styles()

    @property
    def variant(self) -> ProgressBarVariant:
        return self._variant

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        height = 6 if self._variant is ProgressBarVariant.THIN else 22
        return QSize(max(120, super().sizeHint().width()), height)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        height = 6 if self._variant is ProgressBarVariant.THIN else 22
        return QSize(60, height)

    def setValue(self, value: int) -> None:  # noqa: N802 - Qt override
        super().setValue(value)
        if self._is_indeterminate():
            self._sync_loop_animation()
            self.update()
            return

        target = self._target_progress()
        if abs(target - self._display_progress) < 0.001:
            self._display_progress = target
            self._sync_loop_animation()
            self.update()
            return

        Motion.stop_animation(self._value_anim)
        self._value_anim = Motion.animate_value(
            self,
            self._display_progress,
            target,
            self._on_value_step,
            preset=MotionPresets.STATE,
            on_finished=self._on_value_finished,
        )
        self._sync_loop_animation()

    def setRange(self, minimum: int, maximum: int) -> None:  # noqa: N802 - Qt override
        super().setRange(minimum, maximum)
        if self._is_indeterminate():
            Motion.stop_animation(self._value_anim)
            self._value_anim = None
        else:
            self._display_progress = self._target_progress()
        self._sync_loop_animation()
        self.update()

    def setMinimum(self, minimum: int) -> None:  # noqa: N802 - Qt override
        super().setMinimum(minimum)
        if not self._is_indeterminate():
            self._display_progress = self._target_progress()
        self._sync_loop_animation()
        self.update()

    def setMaximum(self, maximum: int) -> None:  # noqa: N802 - Qt override
        super().setMaximum(maximum)
        if not self._is_indeterminate():
            self._display_progress = self._target_progress()
        self._sync_loop_animation()
        self.update()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._sync_loop_animation()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._stop_all_animations()
        super().hideEvent(event)

    def refresh_styles(self) -> None:
        """Publish the variant property and repaint with current theme tokens."""
        self.setProperty("progressVariant", self._variant.value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _is_indeterminate(self) -> bool:
        return self.minimum() == 0 and self.maximum() == 0

    def _target_progress(self) -> float:
        span = self.maximum() - self.minimum()
        if span <= 0:
            return 0.0
        raw = (self.value() - self.minimum()) / span
        return max(0.0, min(1.0, raw))

    def _should_loop(self) -> bool:
        if not self.isVisible() or not Motion.should_animate():
            return False
        if self._is_indeterminate():
            return True
        return 0.0 < self._display_progress < 1.0

    def _sync_loop_animation(self) -> None:
        if self._should_loop():
            if self._loop_anim is None:
                self._loop_anim = Motion.animate_value(
                    self,
                    0.0,
                    1.0,
                    self._on_loop_step,
                    preset=MotionPresets.SHIMMER,
                    loops=-1,
                )
        else:
            if self._loop_anim is not None:
                Motion.stop_animation(self._loop_anim)
                self._loop_anim = None

    def _stop_all_animations(self) -> None:
        Motion.stop_animation(self._value_anim)
        self._value_anim = None
        Motion.stop_animation(self._loop_anim)
        self._loop_anim = None

    def _on_value_step(self, value) -> None:
        self._display_progress = max(0.0, min(1.0, float(value)))
        self.update()

    def _on_value_finished(self) -> None:
        self._value_anim = None
        self._display_progress = self._target_progress()
        self._sync_loop_animation()
        self.update()

    def _on_loop_step(self, value) -> None:
        self._loop_phase = float(value)
        self.update()

    def _on_theme_changed(self, *_args) -> None:
        self.refresh_styles()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        del event
        width = self.width()
        height = self.height()
        if width <= 0 or height <= 0:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        is_thin = self._variant is ProgressBarVariant.THIN
        inset = 0.0 if is_thin else 1.0
        track_rect = QRectF(
            inset,
            inset,
            max(0.0, width - inset * 2.0),
            max(0.0, height - inset * 2.0),
        )
        radius = track_rect.height() / 2.0

        # Track
        track_path = QPainterPath()
        track_path.addRoundedRect(track_rect, radius, radius)
        track_color = QColor(
            Styles.COLOR_SURFACE_LIGHT if is_thin else Styles.COLOR_SURFACE
        )
        painter.fillPath(track_path, track_color)
        if not is_thin:
            border_color = QColor(Styles.COLOR_BORDER)
            painter.setPen(border_color)
            painter.drawPath(track_path)
            painter.setPen(Qt.PenStyle.NoPen)

        accent = QColor(Styles.COLOR_ACCENT)
        painter.save()
        painter.setClipPath(track_path)

        fill_rect = QRectF()
        if self._is_indeterminate():
            seg_width = max(track_rect.width() * 0.34, min(track_rect.width(), 44.0))
            travel = track_rect.width() + seg_width
            x = track_rect.left() - seg_width + travel * self._loop_phase
            fill_rect = QRectF(x, track_rect.top(), seg_width, track_rect.height())
            seg_path = QPainterPath()
            seg_path.addRoundedRect(fill_rect, radius, radius)
            painter.fillPath(seg_path, _accent_gradient(fill_rect, accent))
        elif self._display_progress > 0.0:
            fill_width = track_rect.width() * self._display_progress
            fill_rect = QRectF(
                track_rect.left(),
                track_rect.top(),
                fill_width,
                track_rect.height(),
            )
            fill_path = QPainterPath()
            fill_path.addRoundedRect(fill_rect, radius, radius)
            painter.fillPath(fill_path, _accent_gradient(fill_rect, accent))

            # Subtle shimmer sweep across active determinate progress
            if self._loop_anim is not None and 0.0 < self._display_progress < 1.0:
                shimmer_w = max(28.0, fill_width * 0.38)
                sx = fill_rect.left() - shimmer_w + (fill_width + shimmer_w) * self._loop_phase
                shimmer_rect = QRectF(sx, fill_rect.top(), shimmer_w, fill_rect.height())
                shimmer = QLinearGradient(
                    shimmer_rect.left(),
                    shimmer_rect.top(),
                    shimmer_rect.right(),
                    shimmer_rect.top(),
                )
                transparent = QColor(255, 255, 255, 0)
                highlight = QColor(255, 255, 255, 72)
                shimmer.setColorAt(0.0, transparent)
                shimmer.setColorAt(0.5, highlight)
                shimmer.setColorAt(1.0, transparent)
                painter.save()
                painter.setClipPath(fill_path)
                painter.fillRect(shimmer_rect, shimmer)
                painter.restore()

        painter.restore()

        # Contrast-aware centered label for the default variant
        if not is_thin and self.isTextVisible():
            label = self.text()
            if label:
                font = QFont(self.font())
                font.setWeight(QFont.Weight.DemiBold)
                painter.setFont(font)

                painter.setPen(QColor(Styles.COLOR_TEXT_PRIMARY))
                painter.drawText(track_rect, Qt.AlignmentFlag.AlignCenter, label)

                if not fill_rect.isEmpty():
                    painter.save()
                    fill_clip = QPainterPath()
                    fill_clip.addRoundedRect(fill_rect, radius, radius)
                    painter.setClipPath(fill_clip)
                    painter.setPen(_contrast_ink(accent))
                    painter.drawText(track_rect, Qt.AlignmentFlag.AlignCenter, label)
                    painter.restore()

        painter.end()


__all__ = ["ProgressBar", "ProgressBarVariant"]
