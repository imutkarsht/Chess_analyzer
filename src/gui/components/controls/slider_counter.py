# SPDX-License-Identifier: GPL-3.0-only
"""Slider with a compact minus/value/plus counter."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QSlider, QWidget

from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.components.display.label import Label
from src.gui.theme import Motion, MotionPresets, ThemeManager
from src.gui.theme.typography import TextRole
from src.i18n import tr

_STEP_BUTTON_BASE_PX = 28
_VALUE_LABEL_BASE_PX = 44


class SliderCounter(QWidget):
    """Horizontal slider paired with decrement/increment controls."""

    editingFinished = pyqtSignal()

    def __init__(
        self,
        min_val,
        max_val,
        step=1,
        value=0,
        is_float=False,
        parent=None,
        format_value=None,
    ):
        super().__init__(parent)
        self.min_val = min_val
        self.max_val = max_val
        self.step = step
        self.is_float = is_float
        # Optional display formatter, e.g. thousands separators for large caps.
        self._format_value = format_value

        self._scale = 10 if is_float else 1
        try:
            self._target_value = self._clamp(value)
        except (TypeError, ValueError):
            self._target_value = float(self.min_val)
        self._value_animation = None

        self.setup_ui()
        self.setValue(value)

    def setup_ui(self):
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setObjectName("CounterSlider")
        self.slider.setMinimum(round(self.min_val * self._scale))
        self.slider.setMaximum(round(self.max_val * self._scale))
        self.slider.setSingleStep(round(self.step * self._scale))
        layout.addWidget(self.slider, stretch=1)

        counter_layout = QHBoxLayout()
        counter_layout.setSpacing(4)
        counter_layout.setContentsMargins(0, 0, 0, 0)

        self.minus_btn = Button(
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            icon="minus",
            icon_position="only",
            icon_size=14,
            tooltip=tr("controls.slider.decrease"),
            on_click=self.decrement,
        )
        self.minus_btn.setObjectName("SliderStepButton")
        self.minus_btn.setAccessibleName(tr("controls.slider.decrease"))

        self.value_label = Label("0", role=TextRole.BODY, weight=700)
        self.value_label.setObjectName("SliderValue")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.plus_btn = Button(
            variant=ButtonVariant.HOLLOW,
            size=ButtonSize.SM,
            icon="plus",
            icon_position="only",
            icon_size=14,
            tooltip=tr("controls.slider.increase"),
            on_click=self.increment,
        )
        self.plus_btn.setObjectName("SliderStepButton")
        self.plus_btn.setAccessibleName(tr("controls.slider.increase"))

        counter_layout.addWidget(self.minus_btn)
        counter_layout.addWidget(self.value_label)
        counter_layout.addWidget(self.plus_btn)

        layout.addLayout(counter_layout)

        self.slider.valueChanged.connect(self._on_slider_changed)
        self.slider.sliderReleased.connect(self.editingFinished.emit)
        self.slider.sliderPressed.connect(self._stop_value_animation)

        ThemeManager.instance().theme_changed.connect(self.refresh_styles)
        self.refresh_styles()

    def _apply_scaled_sizes(self) -> None:
        """Match the step buttons and value slot to the active text scale."""
        side = ThemeManager.scaled_px(_STEP_BUTTON_BASE_PX, minimum=1)
        self.minus_btn.setFixedSize(side, side)
        self.plus_btn.setFixedSize(side, side)
        # Force the parent row to re-measure when zoom changes at runtime.
        self.setMinimumHeight(side)
        self.value_label.setMinimumWidth(
            ThemeManager.scaled_px(_VALUE_LABEL_BASE_PX, minimum=1)
        )
        layout = self.layout()
        if layout is not None:
            layout.invalidate()

    def _on_slider_changed(self, val):
        actual_val = val / self._scale
        if self._value_animation is None or self.slider.isSliderDown():
            # User interaction wins over an in-flight button tween.
            self._target_value = actual_val
        self._raw_value = actual_val
        self._update_label(actual_val)

    def _update_label(self, val):
        if self._format_value is not None:
            self.value_label.setText(self._format_value(val))
        elif self.is_float:
            self.value_label.setText(f"{val:.1f}")
        else:
            self.value_label.setText(str(int(val)))

    def _clamp(self, value: float) -> float:
        return max(self.min_val, min(self.max_val, float(value)))

    def _quantize(self, value: float) -> float:
        """Snap to the configured step grid so interrupted tweens stay exact."""
        steps = round((value - self.min_val) / self.step)
        return round(self._clamp(self.min_val + steps * self.step), 6)

    def _stop_value_animation(self) -> None:
        Motion.stop(self.slider, b"value")
        self._value_animation = None

    def _step(self, direction: int) -> None:
        target = self._quantize(self._target_value + direction * self.step)
        self._target_value = target
        self._stop_value_animation()
        if abs(target - self.value()) < 1e-9:
            self._raw_value = target
            self._update_label(target)
            self.editingFinished.emit()
            return
        self._value_animation = Motion.animate(
            self.slider,
            b"value",
            round(target * self._scale),
            preset=MotionPresets.STATE,
        )
        if self._value_animation is None:
            self.editingFinished.emit()
            return
        self._value_animation.finished.connect(self._finish_step)

    def _finish_step(self) -> None:
        self._value_animation = None
        self.editingFinished.emit()

    def decrement(self):
        self._step(-1)

    def increment(self):
        self._step(1)

    def value(self) -> float:
        return self.slider.value() / self._scale

    def set_maximum(self, max_val) -> None:
        """Change the upper bound (used when a token raises the import cap)."""
        self._stop_value_animation()
        self.max_val = max_val
        self.slider.setMaximum(round(max_val * self._scale))
        self._target_value = self._clamp(self._target_value)
        if self.value() > max_val:
            self.setValue(max_val)

    def setValue(self, val):
        try:
            fval = float(val)
        except (ValueError, TypeError):
            fval = self.min_val
        clamped_val = self._clamp(fval)
        self._stop_value_animation()
        self._target_value = clamped_val
        self.slider.blockSignals(True)
        self.slider.setValue(round(clamped_val * self._scale))
        self.slider.blockSignals(False)
        # Keep the caller's requested value in ``text()`` until the owning
        # screen validates it; the slider and label still show the clamp.
        self._raw_value = fval
        self._update_label(clamped_val)

    def text(self) -> str:
        val = getattr(self, "_raw_value", self.slider.value() / self._scale)
        if self._value_animation is not None:
            # A Save clicked mid-tween should persist the step it is heading to.
            val = self._target_value
        if self.is_float:
            return f"{val:.1f}"
        return str(int(val))

    def setText(self, val_str: str):
        self.setValue(val_str)

    def refresh_styles(self, *_args):
        """Re-apply scaled control metrics after theme or text-scale changes."""
        if hasattr(self, "minus_btn"):
            self._apply_scaled_sizes()
            self.updateGeometry()


__all__ = ["SliderCounter"]
