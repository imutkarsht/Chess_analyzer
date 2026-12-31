"""Page container with a snapshot cross-fade between pages.

The fade runs on a single pre-rendered pixmap of the outgoing page instead of a
``QGraphicsOpacityEffect`` over the live page tree. That keeps the cost of a
page transition constant: the history page carries ~200 styled widgets and the
stats dashboard embeds matplotlib canvases, but the animation only composites
one image, so every page transitions at the same frame rate.
"""

from __future__ import annotations

from PyQt6.QtCore import QAbstractAnimation, Qt
from PyQt6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget

from src.gui.components.display.icon_label import IconLabel
from src.gui.theme import Motion, MotionPresets


class FadedStackedWidget(QStackedWidget):
    """Stacked pages that cross-fade through a snapshot overlay."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._fade: QAbstractAnimation | None = None
        self._overlay: IconLabel | None = None

    def _should_animate(self) -> bool:
        return Motion.should_animate()

    def setCurrentIndex(self, index):  # noqa: N802 - Qt override
        if index < 0 or index >= self.count():
            return
        if index == self.currentIndex():
            return

        should_animate = self._should_animate()
        outgoing = self.currentWidget()
        snapshot = None
        if should_animate and outgoing is not None and outgoing.isVisible():
            snapshot = outgoing.grab()

        self._clear_overlay()
        super().setCurrentIndex(index)

        if snapshot is None or snapshot.isNull() or not should_animate:
            return
        self._crossfade(snapshot)

    def _crossfade(self, snapshot) -> None:
        overlay = IconLabel(
            snapshot,
            size=1,
            fixed_size=False,
            scaled=True,
            parent=self,
        )
        overlay.setObjectName("PageTransitionOverlay")
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        overlay.setGeometry(self.rect())
        overlay.show()
        overlay.raise_()

        effect = QGraphicsOpacityEffect(overlay)
        effect.setOpacity(1.0)
        overlay.setGraphicsEffect(effect)

        animation = Motion.animate(
            effect,
            b"opacity",
            0.0,
            start=1.0,
            preset=MotionPresets.PAGE_OUT,
        )
        if animation is None:
            overlay.deleteLater()
            return
        animation.finished.connect(self._clear_overlay)

        self._overlay = overlay
        self._fade = animation

    def _clear_overlay(self) -> None:
        if self._fade is not None:
            Motion.stop_animation(self._fade)
            self._fade = None
        if self._overlay is not None:
            self._overlay.deleteLater()
            self._overlay = None
