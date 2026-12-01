# SPDX-License-Identifier: GPL-3.0-only
"""Spotlight overlay for guided tours.

The overlay paints a scrim with a cutout around the current target and hosts a
focus-trapped bubble. The bubble is a sibling of the scrim so the cutout mask
never clips it.
"""

from __future__ import annotations

from typing import Any

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PyQt6.QtWidgets import (
    QAbstractScrollArea,
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.config.tour.registry import Tour, TourStep
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Label,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets
from src.gui.utils.debounce import Debouncer

BUBBLE_WIDTH = 360
BUBBLE_CONTENT_WIDTH = 320
BODY_TEXT_WIDTH = 300
GAP = 16
EDGE_MARGIN = 12
SPOTLIGHT_PADDING = 6
MAX_BODY_HEIGHT = 220
MIN_BODY_HEIGHT = 48


def _is_alive(widget: Any) -> bool:
    return isinstance(widget, QWidget) and not sip.isdeleted(widget)


class TourBubble(QFrame):
    """The tour card itself. Placement and caret live in the overlay."""

    def __init__(self, parent: QWidget, overlay: TourOverlay) -> None:
        super().__init__(parent)
        self._overlay = overlay
        self.setObjectName("TourBubble")
        self.setFixedWidth(BUBBLE_WIDTH)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Guided tour")
        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 16)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.chapter_label = Label(
            "", role=TextRole.MICRO, tone=TextTone.MUTED, weight=600
        )
        self.chapter_label.setAccessibleName("Tour progress")
        top.addWidget(self.chapter_label)
        top.addStretch(1)
        self.close_btn = Button(
            "",
            ButtonVariant.GHOST,
            ButtonSize.SM,
            icon="times",
            icon_position="only",
            tooltip="Close tour (Esc)",
            on_click=self._on_close,
        )
        self.close_btn.setAccessibleName("Close tour")
        top.addWidget(self.close_btn)
        layout.addLayout(top)

        self.title_label = Label(
            "",
            role=TextRole.SUBHEADING,
            size=16,
            weight=700,
            wrap=True,
        )
        self.title_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        layout.addWidget(self.title_label)

        self.body_scroll = QScrollArea()
        self.body_scroll.setWidgetResizable(True)
        self.body_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.body_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.body_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        Styles.apply_transparent(self.body_scroll)

        self.body_container = QWidget()
        Styles.apply_transparent(self.body_container)
        body_layout = QVBoxLayout(self.body_container)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        self.body_label = Label(
            "",
            role=TextRole.BODY,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        self.body_label.setAlignment(
            Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft
        )
        body_layout.addWidget(self.body_label)
        body_layout.addStretch(1)
        self.body_scroll.setWidget(self.body_container)
        layout.addWidget(self.body_scroll)

        nav = QHBoxLayout()
        nav.setContentsMargins(0, 4, 0, 0)
        nav.setSpacing(8)
        self.back_btn = Button(
            "Back",
            ButtonVariant.FILLED,
            icon="arrow-left",
            on_click=self._on_back,
        )
        self.back_btn.setAccessibleName("Previous tour step")
        nav.addWidget(self.back_btn)
        self.skip_btn = Button(
            "Skip tour",
            ButtonVariant.GHOST,
            on_click=self._on_skip,
        )
        self.skip_btn.setAccessibleName("Skip tour")
        nav.addWidget(self.skip_btn)
        nav.addStretch(1)
        self.next_btn = Button(
            "Next",
            ButtonVariant.PRIMARY,
            icon="arrow-right",
            icon_position="right",
            on_click=self._on_next,
        )
        self.next_btn.setAccessibleName("Next tour step")
        nav.addWidget(self.next_btn)
        layout.addLayout(nav)

    def _on_close(self) -> None:
        self._overlay.dismiss()

    def _on_skip(self) -> None:
        self._overlay.manager.skip()

    def _on_back(self) -> None:
        self._overlay.manager.back()

    def _on_next(self) -> None:
        self._overlay.manager.next()


class TourOverlay(QWidget):
    """Scrim, spotlight cutout, bubble placement, tracking, and focus trap."""

    def __init__(self, parent: QWidget, manager: Any) -> None:
        super().__init__(parent)
        self.manager = manager
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("Guided tour backdrop")
        self.setGeometry(parent.rect())

        self.bubble = TourBubble(parent, self)
        self.bubble.hide()

        self._tour: Tour | None = None
        self._step: TourStep | None = None
        self._index = 0
        self._total = 0
        self._target: QWidget | None = None
        self._spotlight = QRect()
        self._hole = QRect()
        self._caret_side: str | None = None
        self._caret_points: list[QPointF] = []
        self._focus_before: QWidget | None = None
        self._watched: list[QWidget] = []
        self._scroll_connections: list[tuple[Any, Any]] = []
        self._app_filter = False
        self._debouncer = Debouncer(self, interval=60)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def present(
        self, step: TourStep, tour: Tour, index: int, total: int
    ) -> bool:
        """Show one step. Returns False when its target is unavailable."""
        target = self._resolve_target(step)
        if step.target is not None and target is None:
            return False

        first_show = not self.isVisible()
        if first_show:
            self._focus_before = QApplication.focusWidget()

        self._tour = tour
        self._step = step
        self._index = index
        self._total = total
        self._target = target
        self.setGeometry(self.parentWidget().rect())

        if target is not None:
            self._ensure_visible(target)

        self._apply_content(tour, step, index, total)
        self._size_bubble()
        self._compute_geometry(target)
        self._install_watch(target)
        self._install_app_filter()

        self.show()
        self.raise_()
        self.bubble.show()
        self.bubble.raise_()
        if first_show:
            self._fade_in()
        self._announce()
        self.bubble.setFocus(Qt.FocusReason.PopupFocusReason)
        self.update()
        return True

    def hide_tour(self) -> None:
        """Hide the scrim and bubble without touching tour state."""
        self._debouncer.cancel()
        self._clear_watch()
        self._remove_app_filter()
        Motion.stop(self.bubble._opacity, b"opacity")
        self.bubble._opacity.setOpacity(1.0)
        self.bubble.hide()
        self.hide()
        self.clearMask()
        self._spotlight = QRect()
        self._hole = QRect()
        self._caret_points = []
        self._target = None
        self._restore_focus()

    def dismiss(self) -> None:
        self.manager.dismiss()

    def refresh_accent(self) -> None:
        self.refresh_styles()

    def refresh_styles(self) -> None:
        for button in (
            self.bubble.back_btn,
            self.bubble.skip_btn,
            self.bubble.next_btn,
            self.bubble.close_btn,
        ):
            button.refresh_styles()
        self.update()

    def reposition_now(self) -> None:
        """Flush pending layout work immediately (also used by tests)."""
        self._debouncer.cancel()
        self._reposition()

    # ------------------------------------------------------------------
    # Content and sizing
    # ------------------------------------------------------------------
    def _apply_content(
        self, tour: Tour, step: TourStep, index: int, total: int
    ) -> None:
        chapter = tour.title or "Guided tour"
        self.bubble.chapter_label.setText(
            f"{chapter}  ·  Step {index + 1} of {total}"
        )
        self.bubble.title_label.setText(step.title)
        self.bubble.body_label.setText(step.body)
        self.bubble.back_btn.setEnabled(index > 0)
        last = index >= total - 1
        self.bubble.next_btn.setText("Finish" if last else "Next")
        self.bubble.next_btn.setAccessibleName(
            "Finish tour" if last else "Next tour step"
        )

    def _size_bubble(self) -> None:
        self.bubble.title_label.setFixedWidth(BUBBLE_CONTENT_WIDTH)
        title_h = self.bubble.title_label.heightForWidth(BUBBLE_CONTENT_WIDTH)
        self.bubble.title_label.setFixedHeight(max(24, title_h))

        self.bubble.body_label.setFixedWidth(BODY_TEXT_WIDTH)
        body_h = self.bubble.body_label.heightForWidth(BODY_TEXT_WIDTH)
        max_body = max(
            MIN_BODY_HEIGHT,
            min(MAX_BODY_HEIGHT, self.height() - 320),
        )
        body_h = max(MIN_BODY_HEIGHT, min(body_h, max_body))
        self.bubble.body_scroll.setFixedHeight(body_h)

        self.bubble.layout().activate()
        self.bubble.adjustSize()

    # ------------------------------------------------------------------
    # Geometry
    # ------------------------------------------------------------------
    def _target_rect(self, target: QWidget) -> QRect:
        top_left = target.mapToGlobal(QPoint(0, 0))
        # Button overrides ``size`` with a ButtonSize property, so read the
        # widget dimensions directly instead of calling QWidget.size().
        return QRect(
            self.mapFromGlobal(top_left),
            QSize(target.width(), target.height()),
        )

    def _compute_geometry(self, target: QWidget | None) -> None:
        rect = self.rect()
        if target is None:
            self._spotlight = QRect()
            self._hole = QRect()
            self._caret_side = None
            self._caret_points = []
            self.clearMask()
            width = self.bubble.width()
            height = self.bubble.height()
            self.bubble.move(
                max(EDGE_MARGIN, (rect.width() - width) // 2),
                max(EDGE_MARGIN, (rect.height() - height) // 2),
            )
            return

        target_rect = self._target_rect(target)
        self._hole = target_rect.intersected(rect)
        self._spotlight = target_rect.adjusted(
            -SPOTLIGHT_PADDING,
            -SPOTLIGHT_PADDING,
            SPOTLIGHT_PADDING,
            SPOTLIGHT_PADDING,
        ).intersected(rect)

        side = self._choose_side(target_rect)
        self._place_bubble(target_rect, side)
        self._compute_caret(target_rect, side)
        self._apply_mask()

    def _available(self, target_rect: QRect) -> dict[str, int]:
        rect = self.rect()
        return {
            "above": target_rect.top() - GAP - EDGE_MARGIN,
            "below": rect.bottom() - target_rect.bottom() - GAP - EDGE_MARGIN,
            "left": target_rect.left() - GAP - EDGE_MARGIN,
            "right": rect.right() - target_rect.right() - GAP - EDGE_MARGIN,
        }

    def _choose_side(self, target_rect: QRect) -> str:
        available = self._available(target_rect)
        width = self.bubble.width()
        height = self.bubble.height()
        required = {
            "above": height,
            "below": height,
            "left": width,
            "right": width,
        }
        preferred = self._step.placement if self._step is not None else None
        order = [preferred, "below", "above", "right", "left"]
        seen: set[str] = set()
        for side in order:
            if not side or side in seen:
                continue
            seen.add(side)
            if available.get(side, 0) >= required[side]:
                return side
        return max(required, key=lambda side: available[side] - required[side])

    def _place_bubble(self, target_rect: QRect, side: str) -> None:
        rect = self.rect()
        width = self.bubble.width()
        height = self.bubble.height()
        if side == "above":
            x = target_rect.center().x() - width // 2
            y = target_rect.top() - GAP - height
        elif side == "below":
            x = target_rect.center().x() - width // 2
            y = target_rect.bottom() + GAP
        elif side == "left":
            x = target_rect.left() - GAP - width
            y = target_rect.center().y() - height // 2
        else:
            x = target_rect.right() + GAP
            y = target_rect.center().y() - height // 2

        x = max(EDGE_MARGIN, min(x, rect.width() - width - EDGE_MARGIN))
        y = max(EDGE_MARGIN, min(y, rect.height() - height - EDGE_MARGIN))
        self.bubble.move(x, y)

    def _compute_caret(self, target_rect: QRect, side: str) -> None:
        bubble = self.bubble.geometry()
        x = target_rect.center().x()
        y = target_rect.center().y()
        if side == "above":
            x = max(bubble.left() + 20, min(x, bubble.right() - 20))
            base = QPointF(x, bubble.bottom() - 1)
            tip = QPointF(x, target_rect.top() - 4)
            self._caret_points = [
                QPointF(x - 8, base.y()),
                QPointF(x + 8, base.y()),
                tip,
            ]
            self._caret_side = "down"
        elif side == "below":
            x = max(bubble.left() + 20, min(x, bubble.right() - 20))
            base = QPointF(x, bubble.top() + 1)
            tip = QPointF(x, target_rect.bottom() + 4)
            self._caret_points = [
                QPointF(x - 8, base.y()),
                QPointF(x + 8, base.y()),
                tip,
            ]
            self._caret_side = "up"
        elif side == "left":
            y = max(bubble.top() + 20, min(y, bubble.bottom() - 20))
            base = QPointF(bubble.right() - 1, y)
            tip = QPointF(target_rect.left() - 4, y)
            self._caret_points = [
                QPointF(base.x(), y - 8),
                QPointF(base.x(), y + 8),
                tip,
            ]
            self._caret_side = "right"
        else:
            y = max(bubble.top() + 20, min(y, bubble.bottom() - 20))
            base = QPointF(bubble.left() + 1, y)
            tip = QPointF(target_rect.right() + 4, y)
            self._caret_points = [
                QPointF(base.x(), y - 8),
                QPointF(base.x(), y + 8),
                tip,
            ]
            self._caret_side = "left"

    def _apply_mask(self) -> None:
        if self._hole.isNull() or self._hole.isEmpty():
            self.clearMask()
            return
        hole = QRegion(self._hole)
        self.setMask(QRegion(self.rect()).subtracted(hole))

    # ------------------------------------------------------------------
    # Target tracking
    # ------------------------------------------------------------------
    def _resolve_target(self, step: TourStep) -> QWidget | None:
        if step.target is None:
            return None
        try:
            target = step.target(self.parentWidget())
        except Exception:
            return None
        if not _is_alive(target) or not target.isVisible():
            return None
        return target

    @staticmethod
    def _ensure_visible(target: QWidget) -> None:
        parent = target.parentWidget()
        while parent is not None:
            if isinstance(parent, QAbstractScrollArea):
                parent.ensureWidgetVisible(target, 24, 24)
                return
            parent = parent.parentWidget()

    def _install_watch(self, target: QWidget | None) -> None:
        self._clear_watch()
        host = self.parentWidget()
        if host is not None:
            self._watch(host)

        current = target
        while current is not None and current is not host:
            self._watch(current)
            scroll = current.parentWidget()
            while scroll is not None:
                if isinstance(scroll, QScrollArea):
                    for bar in (
                        scroll.verticalScrollBar(),
                        scroll.horizontalScrollBar(),
                    ):
                        slot = self._on_scroll_changed
                        bar.valueChanged.connect(slot)
                        self._scroll_connections.append((bar, slot))
                    break
                scroll = scroll.parentWidget()
            current = current.parentWidget()

    def _watch(self, widget: QWidget) -> None:
        if widget in self._watched or not _is_alive(widget):
            return
        widget.installEventFilter(self)
        self._watched.append(widget)

    def _clear_watch(self) -> None:
        for widget in self._watched:
            if _is_alive(widget):
                widget.removeEventFilter(self)
        self._watched.clear()
        for bar, slot in self._scroll_connections:
            try:
                bar.valueChanged.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._scroll_connections.clear()

    def _on_scroll_changed(self, *_args) -> None:
        self._schedule_reposition()

    def _schedule_reposition(self) -> None:
        if self.isVisible():
            self._debouncer.call(self._reposition)

    def _reposition(self) -> None:
        if not self.isVisible() or self._step is None:
            return
        target = self._resolve_target(self._step)
        if self._step.target is not None and target is None:
            self.manager.on_target_lost()
            return
        self._target = target
        self._size_bubble()
        self._compute_geometry(target)
        self.update()

    # ------------------------------------------------------------------
    # Focus and keyboard
    # ------------------------------------------------------------------
    def _install_app_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and not self._app_filter:
            app.installEventFilter(self)
            self._app_filter = True

    def _remove_app_filter(self) -> None:
        app = QApplication.instance()
        if app is not None and self._app_filter:
            app.removeEventFilter(self)
            self._app_filter = False

    def _inside_bubble(self, widget: QWidget | None) -> bool:
        return widget is not None and (
            widget is self.bubble or self.bubble.isAncestorOf(widget)
        )

    def _focusables(self) -> list[QWidget]:
        return [
            button
            for button in self.bubble.findChildren(Button)
            if button.isVisibleTo(self.bubble) and button.isEnabled()
        ]

    def _move_focus(self, *, backwards: bool) -> None:
        targets = self._focusables()
        if not targets:
            self.bubble.setFocus(Qt.FocusReason.TabFocusReason)
            return
        focus = QApplication.focusWidget()
        if focus not in targets:
            index = len(targets) - 1 if backwards else 0
        else:
            step = -1 if backwards else 1
            index = (targets.index(focus) + step) % len(targets)
        targets[index].setFocus(Qt.FocusReason.TabFocusReason)

    def _focus_bubble(self) -> None:
        if self.isVisible():
            self.bubble.setFocus(Qt.FocusReason.PopupFocusReason)

    def _restore_focus(self) -> None:
        previous = self._focus_before
        self._focus_before = None
        if _is_alive(previous) and previous.isVisible():
            previous.setFocus(Qt.FocusReason.PopupFocusReason)
            return
        host = self.parentWidget()
        if host is not None:
            host.setFocus(Qt.FocusReason.PopupFocusReason)

    def _announce(self) -> None:
        if self._step is None:
            return
        # PyQt6 does not expose QAccessibleEvent, so focus plus a fresh
        # accessible name is the announcement surface screen readers receive.
        name = (
            f"Tour step {self._index + 1} of {self._total}: "
            f"{self._step.title}"
        )
        self.bubble.setAccessibleName(name)
        self.bubble.setAccessibleDescription(self._step.body)

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------
    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        event_type = event.type()

        if event_type in (
            QEvent.Type.Move,
            QEvent.Type.Resize,
            QEvent.Type.Show,
            QEvent.Type.Hide,
            QEvent.Type.LayoutRequest,
            QEvent.Type.ParentChange,
        ) and any(obj is widget for widget in self._watched):
            self._schedule_reposition()
            return False

        if not self.isVisible():
            return False

        if event_type == QEvent.Type.KeyPress:
            focus = QApplication.focusWidget()
            if focus is None or not self._inside_bubble(focus):
                return False
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self.dismiss()
                return True
            if key in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                backwards = key == Qt.Key.Key_Backtab or bool(
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                )
                self._move_focus(backwards=backwards)
                return True
            if key == Qt.Key.Key_Left:
                self.manager.back()
                return True
            if key == Qt.Key.Key_Right:
                self.manager.next()
                return True
            return False

        if event_type == QEvent.Type.FocusIn:
            if QApplication.activePopupWidget() is not None:
                return False
            focus = QApplication.focusWidget()
            if focus is None or focus.window() is not self.window():
                return False
            if not self._inside_bubble(focus):
                QTimer.singleShot(0, self._focus_bubble)
            return False
        return False

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.dismiss()
            return
        if key == Qt.Key.Key_Left:
            self.manager.back()
            return
        if key == Qt.Key.Key_Right:
            self.manager.next()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_reposition()

    def mousePressEvent(self, event):
        event.accept()

    def mouseReleaseEvent(self, event):
        event.accept()

    def wheelEvent(self, event):
        event.accept()

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        scrim = QColor(Styles.COLOR_PIECE_BLACK)
        scrim.setAlpha(150)
        full = QPainterPath()
        full.addRect(QRectF(self.rect()))

        if not self._spotlight.isNull() and not self._spotlight.isEmpty():
            cutout = QPainterPath()
            cutout.addRoundedRect(QRectF(self._spotlight), 12, 12)
            painter.fillPath(full.subtracted(cutout), scrim)

            accent = QColor(Styles.COLOR_ACCENT)
            glow = QColor(accent)
            glow.setAlpha(80)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(glow, 7))
            painter.drawRoundedRect(
                QRectF(self._spotlight).adjusted(-2, -2, 2, 2), 14, 14
            )
            painter.setPen(QPen(accent, 2))
            painter.drawRoundedRect(
                QRectF(self._spotlight).adjusted(-2, -2, 2, 2), 14, 14
            )
        else:
            painter.fillPath(full, scrim)

        if self._caret_points and self.bubble.isVisible():
            caret = QPainterPath()
            caret.moveTo(self._caret_points[0])
            caret.lineTo(self._caret_points[1])
            caret.lineTo(self._caret_points[2])
            caret.closeSubpath()
            painter.setBrush(QColor(Styles.COLOR_SURFACE))
            painter.setPen(QPen(QColor(Styles.COLOR_ACCENT), 2))
            painter.drawPath(caret)

    def _fade_in(self) -> None:
        Motion.fade(
            self.bubble._opacity,
            0.0,
            1.0,
            preset=MotionPresets.OVERLAY_IN,
            parent=self.bubble,
        )


__all__ = ["TourBubble", "TourOverlay"]
