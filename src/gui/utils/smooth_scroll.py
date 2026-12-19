"""Shared wheel scrolling for every scrollable surface in the app.

``SmoothScroll`` owns the behaviour: every device scrolls proportionally to its
input, regardless of OS or whether it reports pixel or angle deltas. Trackpads
and high-resolution wheels stream pixel-for-pixel; discrete wheel notches ease
through one retargetable follower so rapid notches never restart a tween. At a
range edge the event is handed back so a nested outer scroll area can continue.
``SmoothScrollRouter`` installs that behaviour application-wide once, so pages,
dialogs and Qt's own popups do not each re-implement scrolling.

Opt a surface out with :meth:`SmoothScroll.disable` when it owns wheel input
(canvas panning, dropdown value cycling). Areas whose scroll bars are both
``ScrollBarAlwaysOff`` are skipped automatically because they scroll themselves.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, QObject, Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QAbstractScrollArea,
    QApplication,
    QWidget,
)

from src.gui.theme.motion import Motion

if TYPE_CHECKING:
    from PyQt6.QtWidgets import QScrollBar

    from src.gui.theme.motion.motion import ScrollFollower

_MIN_STEP = 32
_MAX_STEP = 160
_DEFAULT_STEP = 48
_WHEEL_NOTCH = 120.0


def _clamp(value: float, low: int, high: int) -> int:
    return int(max(low, min(high, value)))


class SmoothScroll(QObject):
    """Proportional, retargetable wheel scrolling for one scroll area."""

    def __init__(self, area: QAbstractScrollArea, *, step: int | None = None):
        super().__init__(area)
        self.setObjectName("SmoothScroll")
        self._area = area
        self._step = step
        self._pending: dict[int, float] = {}
        self._followers: dict[int, ScrollFollower] = {}
        area.setProperty("smoothScroll", True)
        if isinstance(area, QAbstractItemView):
            # Qt's per-item mode quantises every wheel event to whole rows.
            area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    @staticmethod
    def disable(widget: QWidget) -> None:
        """Exclude a widget and its subtree from routed smooth scrolling."""
        widget.setProperty("smoothScroll", False)

    def handle(self, event) -> bool:
        """Consume a wheel event, or return False to let it propagate."""
        vertical = self._area.verticalScrollBar()
        horizontal = self._area.horizontalScrollBar()
        pixel = event.pixelDelta()
        angle = event.angleDelta()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)

        if shift and horizontal.maximum() > 0:
            return self._apply(
                horizontal,
                pixel.x() or pixel.y(),
                angle.y(),
                event,
            )
        return self._apply(vertical, pixel.y(), angle.y(), event)

    # -- dispatch -----------------------------------------------------------

    def _apply(
        self,
        bar: QScrollBar,
        pixel_delta: int,
        angle_delta: int,
        event,
    ) -> bool:
        phase = event.phase()
        if phase == Qt.ScrollPhase.ScrollBegin:
            self._reset_bar(self._area.verticalScrollBar())
            self._reset_bar(self._area.horizontalScrollBar())
        elif phase == Qt.ScrollPhase.ScrollEnd:
            self._pending.pop(id(bar), None)

        if pixel_delta:
            return self._apply_pixel(bar, pixel_delta, event)
        if not angle_delta:
            return False
        return self._apply_angle(bar, angle_delta, event)

    def _apply_pixel(self, bar: QScrollBar, pixel_delta: int, event) -> bool:
        """Stream pixel-precise input directly, cancelling any eased tween."""
        key = id(bar)
        self._cancel_follower(key)
        self._pending.pop(key, None)
        current = bar.value()
        target = _clamp(current - pixel_delta, bar.minimum(), bar.maximum())
        if target == current:
            event.ignore()
            return False
        bar.setValue(target)
        event.accept()
        return True

    def _apply_angle(self, bar: QScrollBar, angle_delta: int, event) -> bool:
        key = id(bar)
        low, high = bar.minimum(), bar.maximum()
        if high <= low:
            event.ignore()
            return False

        step = self._step or _clamp(
            bar.singleStep() or _DEFAULT_STEP, _MIN_STEP, _MAX_STEP
        )
        delta = -(angle_delta / _WHEEL_NOTCH) * float(step)
        if delta == 0:
            event.ignore()
            return False

        # Discrete wheel notches ease; fine/sub-notch deltas (precision
        # touchpads, hi-res wheels) stream immediately like pixel scrolling.
        eased = Motion.should_animate() and abs(angle_delta) >= _WHEEL_NOTCH
        if eased:
            self._pending.pop(key, None)
            follower = self._follower_for(bar)
            base = follower.target if follower.active else float(bar.value())
            base = max(float(low), min(float(high), base))
            if (delta > 0 and base >= high) or (delta < 0 and base <= low):
                event.ignore()
                return False
            follower.retarget(base + delta)
            event.accept()
            return True

        self._cancel_follower(key)
        current = bar.value()
        if (delta > 0 and current >= high) or (delta < 0 and current <= low):
            self._pending.pop(key, None)
            event.ignore()
            return False

        pending = self._pending.get(key, 0.0) + delta
        whole = int(pending)
        if whole == 0:
            self._pending[key] = pending
            event.accept()
            return True

        target = _clamp(current + whole, low, high)
        if target == current:
            self._pending.pop(key, None)
            event.ignore()
            return False

        remainder = pending - (target - current)
        if (delta > 0 and target >= high) or (delta < 0 and target <= low):
            # Drop overshoot at an edge so reversing reacts immediately.
            remainder = 0.0
        self._pending[key] = remainder
        bar.setValue(target)
        event.accept()
        return True

    # -- followers ----------------------------------------------------------

    def _follower_for(self, bar: QScrollBar) -> ScrollFollower:
        key = id(bar)
        follower = self._followers.get(key)
        if follower is None:
            follower = Motion.scroll_follower(bar)
            self._followers[key] = follower
        return follower

    def _cancel_follower(self, key: int) -> None:
        follower = self._followers.get(key)
        if follower is not None:
            follower.cancel()

    def _reset_bar(self, bar: QScrollBar) -> None:
        key = id(bar)
        self._pending.pop(key, None)
        self._cancel_follower(key)


def _scrolling_area(widget: QWidget) -> QAbstractScrollArea | None:
    """Nearest scroll area above ``widget`` that is allowed to smooth-scroll."""
    node: QWidget | None = widget
    while node is not None:
        if node.property("smoothScroll") is False:
            return None
        if isinstance(node, QAbstractScrollArea):
            self_managed = (
                node.verticalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                and node.horizontalScrollBarPolicy()
                == Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            )
            return None if self_managed else node
        node = node.parentWidget()
    return None


def scroller_for(area: QAbstractScrollArea) -> SmoothScroll:
    """Return the area's own scroller, attaching one on first use.

    The lookup must be direct-children-only: a recursive ``findChild`` happily
    returns a scroller attached to a *nested* area (e.g. the sortable list inside
    a settings card), which would leave the visible page unable to scroll.
    """
    scroller = area.findChild(
        SmoothScroll,
        "SmoothScroll",
        Qt.FindChildOption.FindDirectChildrenOnly,
    )
    if scroller is None:
        scroller = SmoothScroll(area)
    return scroller


class SmoothScrollRouter(QObject):
    """Application-wide wheel router: one install covers every scroll surface."""

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.setObjectName("SmoothScrollRouter")

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if event.type() is not QEvent.Type.Wheel or not isinstance(obj, QWidget):
            return False
        area = _scrolling_area(obj)
        if area is None:
            return False
        return scroller_for(area).handle(event)


def install_smooth_scrolling(app: QApplication | None = None) -> SmoothScrollRouter | None:
    """Install the router once on the application (idempotent)."""
    app = app or QApplication.instance()
    if app is None:
        return None
    router = app.findChild(SmoothScrollRouter, "SmoothScrollRouter")
    if router is None:
        router = SmoothScrollRouter(app)
        app.installEventFilter(router)
    return router
