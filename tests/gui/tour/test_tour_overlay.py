# SPDX-License-Identifier: GPL-3.0-only
"""Spotlight placement, tracking, focus, keyboard, and accessibility."""

from __future__ import annotations

import pytest
from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication, QScrollArea, QWidget

from src.config.tour.registry import Tour, TourStep
from src.gui.components import Button
from src.gui.theme import Motion
from src.gui.tour.overlay import TourOverlay

APP_VERSION = "2.7.0"


class _StubManager:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def next(self) -> None:
        self.calls.append("next")

    def back(self) -> None:
        self.calls.append("back")

    def skip(self) -> None:
        self.calls.append("skip")

    def dismiss(self) -> None:
        self.calls.append("dismiss")

    def on_target_lost(self) -> None:
        self.calls.append("target_lost")


def _step(
    target=None,
    *,
    title: str = "First step",
    body: str = "Short body.",
    placement: str | None = None,
) -> TourStep:
    return TourStep(
        id="page.test.step",
        title=title,
        body=body,
        since=APP_VERSION,
        target=target,
        placement=placement,
    )


def _tour(total: int = 2) -> Tour:
    return Tour(
        id="page.test",
        version=1,
        kind="page",
        title="Test tour",
        page_index=0,
        steps=tuple(_step(title=f"Step {i}") for i in range(total)),
    )


def _target_callable(widget: QWidget):
    return lambda _host: widget


@pytest.fixture
def host(qapp, qtbot):
    window = QWidget()
    window.resize(900, 700)
    qtbot.addWidget(window)
    window.show()
    qapp.processEvents()
    yield window
    window.close()


def _overlay(host: QWidget, qtbot) -> tuple[TourOverlay, _StubManager]:
    manager = _StubManager()
    overlay = TourOverlay(host, manager)
    qtbot.addWidget(overlay)
    return overlay, manager


def _show(
    overlay: TourOverlay,
    target: QWidget | None,
    *,
    index: int = 0,
    total: int = 2,
    placement: str | None = None,
) -> bool:
    step = _step(
        _target_callable(target) if target is not None else None,
        title=f"Step {index + 1}",
        placement=placement,
    )
    result = overlay.present(step, _tour(total), index, total)
    QApplication.processEvents()
    return result


def _rect_in_host(host: QWidget, target: QWidget) -> QRect:
    return QRect(
        target.mapTo(host, QPoint(0, 0)),
        QSize(target.width(), target.height()),
    )


def test_bubble_is_placed_without_overlapping_the_target(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 140, 60)
    target.show()

    assert _show(overlay, target) is True

    target_rect = _rect_in_host(host, target)
    assert overlay.bubble.geometry().intersects(target_rect) is False
    assert host.rect().contains(overlay.bubble.geometry())
    assert overlay._caret_side in {"up", "down", "left", "right"}
    assert overlay.mask().contains(target_rect.center()) is False
    assert overlay.mask().contains(QPoint(host.width() - 4, host.height() - 4))

    btn = Button("Load Game")
    btn.setParent(host)
    btn.setGeometry(40, 140, 140, 40)
    btn.show()
    assert _show(overlay, btn) is True
    assert overlay.bubble.geometry().intersects(_rect_in_host(host, btn)) is False


def test_bubble_flips_and_clamps_near_window_edges(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(760, 600, 120, 60)
    target.show()

    assert _show(overlay, target) is True

    target_rect = _rect_in_host(host, target)
    assert overlay.bubble.geometry().intersects(target_rect) is False
    assert host.rect().contains(overlay.bubble.geometry())


def test_full_window_target_hides_caret_instead_of_inverting(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(20, 120, host.width() - 40, host.height() - 140)
    target.show()

    assert _show(overlay, target) is True
    assert overlay._caret_side is None
    assert overlay._caret_points == []
    assert overlay._caret.isVisible() is False


def test_reposition_tracks_target_move_and_window_resize(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()
    assert _show(overlay, target) is True
    first = overlay.bubble.geometry()

    target.move(500, 300)
    overlay.reposition_now()
    second = overlay.bubble.geometry()
    assert second != first
    assert second.intersects(_rect_in_host(host, target)) is False

    host.resize(1100, 800)
    overlay.setGeometry(host.rect())
    overlay.reposition_now()
    assert host.rect().contains(overlay.bubble.geometry())


def test_scroll_tracking_follows_the_target(host, qtbot) -> None:
    scroll = QScrollArea(host)
    scroll.setGeometry(20, 20, 420, 300)
    container = QWidget()
    container.setMinimumHeight(1100)
    target = QWidget(container)
    target.setGeometry(30, 800, 140, 60)
    scroll.setWidget(container)
    scroll.show()
    target.show()
    QApplication.processEvents()

    overlay, _manager = _overlay(host, qtbot)
    assert _show(overlay, target) is True
    assert scroll.verticalScrollBar().value() > 0

    scroll.verticalScrollBar().setValue(0)
    overlay._debouncer.flush()
    assert overlay.bubble.geometry().intersects(_rect_in_host(host, target)) is False


def test_target_loss_and_hidden_targets_are_handled(host, qtbot) -> None:
    overlay, manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()
    assert _show(overlay, target) is True

    target.hide()
    overlay.reposition_now()

    assert manager.calls == ["target_lost"]
    assert _show(overlay, target) is False


def test_targetless_step_centers_without_a_cutout(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)

    assert _show(overlay, None) is True

    assert overlay._spotlight.isNull()
    assert overlay.mask().isEmpty()
    assert host.rect().contains(overlay.bubble.geometry())
    assert abs(overlay.bubble.geometry().center().x() - host.rect().center().x()) < 2


def test_focus_moves_into_the_bubble_and_restores(host, qtbot) -> None:
    outside = QWidget(host)
    outside.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    outside.setGeometry(10, 10, 50, 30)
    outside.show()
    QApplication.setActiveWindow(host)
    outside.setFocus()
    QApplication.processEvents()

    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()
    assert _show(overlay, target) is True

    focus = QApplication.focusWidget()
    assert overlay._inside_bubble(focus) is True

    overlay._move_focus(backwards=False)
    assert overlay._inside_bubble(QApplication.focusWidget()) is True

    overlay.hide_tour()
    QApplication.processEvents()
    assert QApplication.focusWidget() is outside


def test_keyboard_shortcuts_reach_the_manager(host, qtbot) -> None:
    overlay, manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()
    assert _show(overlay, target) is True

    QApplication.sendEvent(
        overlay.bubble,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Tab,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    assert overlay._inside_bubble(QApplication.focusWidget()) is True
    QApplication.sendEvent(
        overlay.bubble,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Backtab,
            Qt.KeyboardModifier.ShiftModifier,
        ),
    )
    assert overlay._inside_bubble(QApplication.focusWidget()) is True

    QApplication.sendEvent(
        overlay.bubble,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    QApplication.sendEvent(
        overlay.bubble,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Left,
            Qt.KeyboardModifier.NoModifier,
        ),
    )
    QApplication.sendEvent(
        overlay.bubble,
        QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Right,
            Qt.KeyboardModifier.NoModifier,
        ),
    )

    assert manager.calls == ["dismiss", "back", "next"]
    assert overlay.bubble.back_btn.isEnabled() is False
    assert overlay.bubble.next_btn.text() == "Next"
    assert "Tour step 1 of 2: Step 1" in overlay.bubble.accessibleName()

    assert _show(overlay, target, index=1, total=2) is True
    assert overlay.bubble.back_btn.isEnabled() is True
    assert overlay.bubble.next_btn.text() == "Finish"
    assert "Tour step 2 of 2: Step 2" in overlay.bubble.accessibleName()


def test_long_body_scrolls(host, qtbot) -> None:
    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()
    long_body = " ".join(["Long tour explanation."] * 80)

    assert _show(overlay, target) is True
    overlay.bubble.body_label.setText(long_body)
    overlay._size_bubble()
    overlay.reposition_now()
    QApplication.processEvents()

    assert overlay.bubble.body_scroll.verticalScrollBar().maximum() > 0


def test_reduced_motion_skips_the_fade(host, qtbot) -> None:
    Motion.set_enabled(False)
    try:
        overlay, _manager = _overlay(host, qtbot)
        target = QWidget(host)
        target.setGeometry(40, 40, 120, 60)
        target.show()

        assert _show(overlay, target) is True
        assert overlay.bubble._opacity.opacity() == 1.0
    finally:
        Motion.set_enabled(None)


def test_bubble_receives_stylesheet_under_scoped_host(host, qtbot) -> None:
    from src.gui.theme import ThemeManager

    overlay, _manager = _overlay(host, qtbot)
    target = QWidget(host)
    target.setGeometry(40, 40, 120, 60)
    target.show()

    app = QApplication.instance()
    previous_sheet = app.styleSheet() if app is not None else ""
    ThemeManager.register_scoped_host(host)
    Motion.set_enabled(True)
    try:
        overlay.bubble.refresh_styles()
        assert _show(overlay, target) is True
        assert len(overlay.bubble.styleSheet()) > 50
        assert overlay.bubble._opacity.parent() is overlay.bubble
    finally:
        overlay.hide()
        Motion.set_enabled(None)
        ThemeManager.unregister_scoped_host(host)
        if app is not None:
            app.processEvents()
            if previous_sheet:
                ThemeManager.apply_app_stylesheet()
            elif app.styleSheet():
                app.setStyleSheet("")
