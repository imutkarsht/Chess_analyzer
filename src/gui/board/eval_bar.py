from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QWidget

from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets, ThemeManager


class EvalBarWidget(QWidget):
    def __init__(self):
        super().__init__()
        self.apply_text_scale()
        self.cp = 0.0
        self.target_cp = 0.0
        self.mate = None  # None, positive int (White mate), negative int (Black mate)
        self._animation = None

    def apply_text_scale(self) -> None:
        """Keep bar width and label legible across UI text scaling presets."""
        self.setFixedWidth(ThemeManager.scaled_px(24))
        self.update()

    def set_eval(self, cp=None, mate=None):
        try:
            self.target_cp = float(cp) if cp is not None else 0.0
            self.mate = mate
            # Mates are discrete; snap instead of interpolating through values.
            if (
                mate is not None
                or not Motion.should_animate()
                or abs(self.target_cp - self.cp) <= 1
            ):
                self._stop_animation()
                self.cp = self.target_cp
            else:
                self._start_animation()
            self.update()
        except (RuntimeError, AttributeError):
            pass

    def _start_animation(self) -> None:
        self._stop_animation()
        self._animation = Motion.animate_value(
            self,
            self.cp,
            self.target_cp,
            self._set_cp,
            preset=MotionPresets.STATE,
        )

    def _stop_animation(self) -> None:
        animation, self._animation = self._animation, None
        Motion.stop_animation(animation)

    def _set_cp(self, value) -> None:
        self.cp = float(value)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = self.width()
        height = self.height()

        # Background (Black/Dark Grey)
        painter.fillRect(0, 0, width, height, QColor(Styles.COLOR_EVAL_BAR_BG))

        # Calculate White's height percentage
        white_pct = 0.5

        if self.mate is not None:
            if self.mate > 0:
                white_pct = 1.0  # White wins
            else:
                white_pct = 0.0  # Black wins
        else:
            # Sigmoid-like scaling for CP
            # Using a simple clamp for now: +/- 400 (4 pawns) = 100% advantage visually?
            clamped_cp = max(-1000, min(1000, self.cp))
            # Map -1000..1000 to 0..1
            white_pct = (clamped_cp + 1000) / 2000

        # Draw White bar
        white_height = height * white_pct
        white_top = height - white_height

        # Draw Black part (top)
        painter.fillRect(0, 0, width, int(white_top), QColor(Styles.COLOR_EVAL_BAR_BG))

        # Draw White part (bottom)
        painter.fillRect(0, int(white_top), width, int(white_height), QColor(Styles.COLOR_EVAL_BAR_FG))

        # Draw numeric label if space permits
        if height > 50:
            font = painter.font()
            font.setPixelSize(max(8, ThemeManager.scaled_px(10)))
            font.setBold(True)
            painter.setFont(font)

            label_text = ""
            if self.mate is not None:
                label_text = f"M{abs(self.mate)}"
            else:
                label_text = f"{abs(self.cp) / 100:.1f}"

            # Keep the label on the winning side's fill: dark text on the
            # white (bottom) area, light text on the dark (top) area.
            if white_pct > 0.5:
                painter.setPen(QColor(Styles.COLOR_EVAL_BAR_BG))
            else:
                painter.setPen(QColor(Styles.COLOR_EVAL_BAR_FG))
            x, y, w, h = self._label_rect()
            painter.drawText(
                x,
                y,
                w,
                h,
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                label_text,
            )

    def _label_rect(self) -> tuple[int, int, int, int]:
        """Geometry of the numeric label, fully inside the bar.

        The label used to be drawn from ``height - 5`` downwards, so when
        White was winning it fell outside the widget and was clipped away.
        """
        if self.mate is not None:
            white_wins = self.mate > 0
        else:
            white_wins = self.cp > 0
        if white_wins:
            return 0, max(0, self.height() - 22), self.width(), 20
        return 0, 2, self.width(), 20
