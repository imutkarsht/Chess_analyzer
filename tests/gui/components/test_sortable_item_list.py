# SPDX-License-Identifier: GPL-3.0-only
"""The sortable list component shared by settings pages."""

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QPixmap

from src.gui.components import SortableItem, SortableItemList
from src.gui.components.lists.sortable_item_list import _SortableItemDelegate
from src.gui.theme import Motion


def _list_with_rows(qtbot, rows=4):
    widget = SortableItemList()
    qtbot.addWidget(widget)
    widget.resize(400, 300)
    widget.set_items(
        [SortableItem(str(index), f"Item {index}") for index in range(rows)]
    )
    widget.set_visible_rows(rows)
    widget.show()
    return widget


def test_move_item_reorders_and_emits(qapp):
    widget = SortableItemList()
    widget.set_items(
        [
            SortableItem("one", "One"),
            SortableItem("two", "Two"),
            SortableItem("three", "Three"),
        ]
    )
    changes = []
    widget.order_changed.connect(changes.append)

    widget.move_item(0, 2)

    assert widget.keys() == ["two", "three", "one"]
    assert changes == [["two", "three", "one"]]
    widget.deleteLater()


class _DropEvent:
    def __init__(self, source, position):
        self._source = source
        self._position = position
        self.accepted = False
        self.drop_action = None

    def source(self):
        return self._source

    def position(self):
        return self._position

    def setDropAction(self, action):
        self.drop_action = action

    def accept(self):
        self.accepted = True

    def ignore(self):
        self.accepted = False


def test_drop_event_moves_row_without_deleting_it(qapp, qtbot):
    widget = _list_with_rows(qtbot, rows=3)

    last_rect = widget.visualRect(widget.model().index(2, 0))
    event = _DropEvent(
        widget,
        QPointF(last_rect.center().x(), last_rect.bottom()),
    )
    widget._drag_source_row = 0
    widget.dropEvent(event)

    assert event.accepted is True
    assert widget.keys() == ["1", "2", "0"]
    assert widget.count() == 3


def test_drag_opens_an_animated_gap_for_the_source_row(qtbot):
    widget = _list_with_rows(qtbot)
    widget._drag_source_row = 0
    widget._drag_active = True

    row_rect = widget.visualRect(widget.model().index(2, 0))
    widget._update_drop_target(
        QPointF(row_rect.center().x(), row_rect.bottom() - 2)
    )

    assert widget._drop_row == 3
    assert widget._offsets == [0.0, -64.0, -64.0, 0.0]
    assert widget.is_dragged_row(0) is True
    gap = widget._gap_rect()
    assert gap is not None
    assert gap.top() == 130


def test_drag_gap_shift_animates_when_motion_is_enabled(qtbot, monkeypatch):
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    widget = _list_with_rows(qtbot)
    widget._drag_source_row = 0
    widget._drag_active = True

    row_rect = widget.visualRect(widget.model().index(2, 0))
    widget._update_drop_target(
        QPointF(row_rect.center().x(), row_rect.bottom() - 2)
    )

    assert widget._offset_animation is not None
    qtbot.waitUntil(
        lambda: widget._offsets == [0.0, -64.0, -64.0, 0.0],
        timeout=1000,
    )


def test_drop_clears_the_gap_and_drag_state(qtbot):
    widget = _list_with_rows(qtbot)
    widget._drag_source_row = 0
    widget._drag_active = True
    row_rect = widget.visualRect(widget.model().index(2, 0))
    widget._update_drop_target(
        QPointF(row_rect.center().x(), row_rect.bottom() - 2)
    )

    event = _DropEvent(
        widget, QPointF(row_rect.center().x(), row_rect.bottom() - 2)
    )
    widget.dropEvent(event)

    assert event.accepted is True
    assert widget.keys() == ["1", "2", "0", "3"]
    assert widget._drag_source_row is None
    assert widget._drag_active is False
    assert widget.hover_suppressed is True
    assert widget._offsets == [0.0, 0.0, 0.0, 0.0]


def test_cancelled_drag_restores_row_positions(qtbot):
    widget = _list_with_rows(qtbot)
    widget._drag_source_row = 0
    widget._drag_active = True
    widget._offsets = widget._target_offsets(3)

    widget._cancel_drag()

    assert widget._drag_source_row is None
    assert widget._drag_active is False
    assert widget._offsets == [0.0, 0.0, 0.0, 0.0]


def test_native_autoscroll_is_disabled(qtbot):
    widget = _list_with_rows(qtbot, rows=3)

    assert widget.hasAutoScroll() is False
    assert widget.viewport().hasMouseTracking() is True
    assert widget.item(0).text() == "Item 0"
    assert (
        widget.item(0).data(Qt.ItemDataRole.AccessibleTextRole)
        == "Item 0."
    )


def test_pixmap_centering_uses_logical_size_on_high_dpi(qapp):
    pixmap = QPixmap(32, 32)
    pixmap.setDevicePixelRatio(2.0)

    assert pixmap.height() == 32
    assert _SortableItemDelegate._pixmap_top(pixmap, 30) == 22


def test_autoscroll_moves_the_list_during_drag(qapp, qtbot):
    widget = _list_with_rows(qtbot, rows=12)
    widget.set_visible_rows(3)

    bar = widget.verticalScrollBar()
    bar.setValue(0)
    widget._autoscroll_delta = 14
    widget._autoscroll_step()

    assert bar.value() > 0
