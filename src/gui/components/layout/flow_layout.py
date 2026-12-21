# SPDX-License-Identifier: GPL-3.0-only
"""Wrapping row layout for chips, buttons, and inline metadata."""

from __future__ import annotations

from PyQt6.QtCore import QRect, QSize, Qt
from PyQt6.QtWidgets import QLayout, QWidget


class FlowLayout(QLayout):
    """Left-to-right layout that wraps items onto new lines when needed.

    Items that support height-for-width (wrapped labels) shrink to the row
    width and grow vertically instead of overflowing. Set the widget property
    ``fullRow`` to force an item onto its own line.
    """

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        horizontal_spacing: int = 6,
        vertical_spacing: int = 6,
        alignment: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft,
    ) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h_space = horizontal_spacing
        self._v_space = vertical_spacing
        self._alignment = alignment
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802 - Qt override
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802 - Qt override
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802 - Qt override
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802 - Qt override
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt override
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        """Single-row ideal size so containers hug one line when space allows."""
        width = 0
        height = 0
        visible = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = self._item_hint(item)
            if visible:
                width += self._h_space
            width += hint.width()
            height = max(height, hint.height())
            visible += 1
        margins = self.contentsMargins()
        return QSize(
            width + margins.left() + margins.right(),
            height + margins.top() + margins.bottom(),
        )

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt override
        size = QSize()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            minimum = item.minimumSize()
            if widget is not None and widget.hasHeightForWidth():
                minimum = QSize(
                    min(hint.width(), max(minimum.width(), 1)),
                    max(hint.height(), minimum.height()),
                )
            else:
                minimum = QSize(
                    max(hint.width(), minimum.width()),
                    max(hint.height(), minimum.height()),
                )
            size = size.expandedTo(minimum)
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )

    @staticmethod
    def _item_hint(item) -> QSize:
        """Layout width hint: buttons keep their text width, labels may wrap."""
        widget = item.widget()
        hint = item.sizeHint()
        minimum = item.minimumSize()
        if widget is not None and widget.hasHeightForWidth():
            return QSize(hint.width(), max(hint.height(), minimum.height()))
        return QSize(
            max(hint.width(), minimum.width()),
            max(hint.height(), minimum.height()),
        )

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(),
            margins.top(),
            -margins.right(),
            -margins.bottom(),
        )
        available = max(effective.width(), 0)
        rows: list[tuple[list[tuple], int, int]] = []
        row: list[tuple] = []
        row_width = 0
        row_height = 0

        def flush() -> None:
            nonlocal row, row_width, row_height
            if row:
                rows.append((row, row_width, row_height))
                row = []
                row_width = 0
                row_height = 0

        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = self._item_hint(item)
            if widget is not None and bool(widget.property("fullRow")):
                flush()
                width = max(available, 1)
                height = hint.height()
                if widget.hasHeightForWidth():
                    height = max(height, widget.heightForWidth(width))
                rows.append(([(item, width, height)], width, height))
                continue
            width = hint.width()
            height = hint.height()
            if widget is not None and widget.hasHeightForWidth():
                if available and width > available:
                    width = available
                height = max(height, widget.heightForWidth(width))
            if row and row_width + self._h_space + width > available + 1:
                flush()
            if row:
                row_width += self._h_space
            row.append((item, width, height))
            row_width += width
            row_height = max(row_height, height)
        flush()

        alignment = Qt.AlignmentFlag(self._alignment)
        y = effective.y()
        for items, width, height in rows:
            if alignment & Qt.AlignmentFlag.AlignHCenter:
                x = effective.x() + max(0, (available - width) // 2)
            elif alignment & Qt.AlignmentFlag.AlignRight:
                x = effective.x() + max(0, available - width)
            else:
                x = effective.x()
            for item, item_width, item_height in items:
                if not test_only:
                    item.setGeometry(QRect(x, y, item_width, item_height))
                x += item_width + self._h_space
            y += height + self._v_space
        if rows:
            y -= self._v_space
        return y - rect.y() + margins.bottom()
