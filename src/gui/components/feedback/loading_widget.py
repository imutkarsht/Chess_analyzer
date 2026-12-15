
from PyQt6.QtCore import Qt, QTimer, pyqtProperty
from PyQt6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from src.gui.components.display.label import Label
from src.gui.theme import Motion, MotionInterval, MotionPresets
from src.gui.theme.typography import TextRole, TextTone
from src.i18n import tr


class LoadingOverlay(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setVisible(False)
        self.setCursor(Qt.CursorShape.WaitCursor)

        # Spinner state
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.rotate)

        # Shimmer state
        self._shimmer_pos = 0.0
        self._shimmer_animation = None

        # Layout for text
        self.layout = QVBoxLayout(self)
        self.layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.layout.setSpacing(10)

        self.text_label = Label(
            "",
            role=TextRole.SECTION_TITLE,
            weight=700,
        )
        self.sub_label = Label(
            "",
            role=TextRole.BODY_LARGE,
            tone=TextTone.MUTED,
        )

        self.layout.addStretch()
        self.layout.addSpacing(60)
        self.layout.addWidget(self.text_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self.layout.addWidget(self.sub_label, alignment=Qt.AlignmentFlag.AlignCenter)
        self.layout.addStretch()

    @pyqtProperty(float)
    def shimmer_pos(self):
        return self._shimmer_pos

    @shimmer_pos.setter
    def shimmer_pos(self, value):
        self._shimmer_pos = value
        self.update()

    def start(self, text: str | None = None, sub_text: str = ""):
        self.text_label.setText(tr("common.loading") if text is None else text)
        self.sub_label.setText(sub_text)
        self.sub_label.setVisible(bool(sub_text))
        self.setVisible(True)
        self.raise_()
        if Motion.should_animate(essential=True):
            self.timer.start(Motion.interval(MotionInterval.SPINNER))
            self._shimmer_animation = Motion.animate(
                self,
                b"shimmer_pos",
                1.0,
                preset=MotionPresets.SHIMMER,
                loops=-1,
            )
        else:
            self.timer.stop()
            self._shimmer_animation = None
        parent = self.parent()
        if parent:
            self.resize(parent.size())

    def stop(self):
        self.timer.stop()
        Motion.stop(self, b"shimmer_pos")
        self._shimmer_animation = None
        self.setVisible(False)

    def rotate(self):
        if not Motion.should_animate(essential=True):
            self.timer.stop()
            return
        self.angle = (self.angle + 30) % 360
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Semi-transparent background with shimmer
        painter.fillRect(self.rect(), QColor(0, 0, 0, 140))

        # Shimmer effect
        shimmer_width = self.width() * 0.3
        shimmer_x = -shimmer_width + (self.width() + shimmer_width) * self._shimmer_pos

        gradient = QLinearGradient(shimmer_x, 0, shimmer_x + shimmer_width, self.height())
        gradient.setColorAt(0, QColor(255, 255, 255, 0))
        gradient.setColorAt(0.5, QColor(255, 255, 255, 15))
        gradient.setColorAt(1, QColor(255, 255, 255, 0))
        painter.fillRect(self.rect(), gradient)

        # Draw Spinner
        center_x = self.width() / 2
        center_y = self.height() / 2
        radius = 20

        painter.translate(center_x, center_y)
        painter.rotate(self.angle)

        pen = QPen(QColor("white"))
        pen.setWidth(4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)

        # Draw 8 ticks
        for i in range(8):
            painter.rotate(45)
            opacity = (i + 1) / 8.0
            color = QColor("white")
            color.setAlphaF(opacity)
            pen.setColor(color)
            painter.setPen(pen)
            painter.drawLine(radius + 5, 0, radius + 15, 0)

    def resizeEvent(self, event):
        if self.parent():
            self.resize(self.parent().size())
        super().resizeEvent(event)

