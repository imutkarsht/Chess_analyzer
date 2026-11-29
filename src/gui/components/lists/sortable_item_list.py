# SPDX-License-Identifier: GPL-3.0-only
"""Generic drag-and-drop sortable list for rich settings rows.

The list owns the whole drag interaction instead of delegating it to
``QListWidget``'s internal move: the source row is hidden, the insertion gap
opens with an eased shift, and the rows settle after the drop. Qt's native
auto-scroll is disabled so this component's 60 fps autoscroll is the only
scroll driver while a row is in flight.
"""

from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import (
    QAbstractAnimation,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QSize,
    Qt,
    QTimer,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QCursor, QDrag, QFont, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFrame,
    QListWidget,
    QListWidgetItem,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from src.gui.icons import icon_pixmap
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionInterval, MotionPresets
from src.gui.utils.smooth_scroll import SmoothScroll

_KEY_ROLE = Qt.ItemDataRole.UserRole
_TITLE_ROLE = Qt.ItemDataRole.UserRole + 1
_DESCRIPTION_ROLE = Qt.ItemDataRole.UserRole + 2
_ICON_ROLE = Qt.ItemDataRole.UserRole + 3
_ROW_HEIGHT = 64
_HANDLE_WIDTH = 40
_DRAG_MIME = "application/x-sortable-item"


@dataclass(frozen=True)
class SortableItem:
    """One row in a :class:`SortableItemList`."""

    key: str
    title: str
    description: str = ""
    icon: str = ""


class _SortableItemDelegate(QStyledItemDelegate):
    """Paint a clean row with neutral hover and selection states."""

    def __init__(self, list_widget: SortableItemList) -> None:
        super().__init__(list_widget)
        self._list = list_widget

    def sizeHint(self, option, index) -> QSize:  # noqa: N802 - Qt override
        return QSize(0, self._list.row_height())

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index) -> None:
        if self._list.is_dragged_row(index.row()):
            return

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.translate(0.0, self._list.row_offset(index.row()))

        rect = option.rect.adjusted(0, 2, 0, -2)
        hovered = bool(
            option.state & QStyle.StateFlag.State_MouseOver
        ) and not self._list.is_dragging and not self._list.hover_suppressed
        selected = bool(option.state & QStyle.StateFlag.State_Selected)

        base = QColor(
            Styles.COLOR_HIGHLIGHT if hovered else Styles.COLOR_SURFACE_LIGHT
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(base)
        painter.drawRoundedRect(rect, 8, 8)

        if selected:
            accent = QColor(Styles.COLOR_ACCENT)
            accent.setAlphaF(0.12)
            painter.setBrush(accent)
            painter.drawRoundedRect(rect, 8, 8)

        border = QColor(
            Styles.COLOR_ACCENT
            if selected
            else Styles.COLOR_BORDER_LIGHT
            if hovered
            else Styles.COLOR_BORDER
        )
        if selected:
            border.setAlphaF(0.55)
        pen = QPen(border)
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 8, 8)

        self._list.paint_row(painter, rect, index, hovered, option.font)
        painter.restore()

    @staticmethod
    def _draw_handle(
        painter: QPainter,
        rect: QRect,
        hovered: bool,
        center_y: int,
    ) -> None:
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(
            QColor(
                Styles.COLOR_TEXT_SECONDARY
                if hovered
                else Styles.COLOR_TEXT_MUTED
            )
        )
        for column in (0, 1):
            x = rect.left() + 18 + column * 6
            for row in (-1, 0, 1):
                painter.drawEllipse(
                    int(x),
                    int(center_y + row * 5 - 2),
                    3,
                    3,
                )

    @staticmethod
    def _title_rect(rect: QRect) -> QRect:
        text_left = rect.left() + 74
        return rect.adjusted(text_left - rect.left(), 10, -16, -30)

    @staticmethod
    def _pixmap_top(pixmap: QPixmap, center_y: float) -> int:
        """Top edge for a high-DPI pixmap drawn in logical coordinates."""
        ratio = pixmap.devicePixelRatio() or 1.0
        return int(round(center_y - (pixmap.height() / ratio) / 2))

    @staticmethod
    def _draw_icon(
        painter: QPainter,
        rect: QRect,
        center_y: int,
        icon_name: str,
    ) -> None:
        if not icon_name:
            return
        pixmap = icon_pixmap(icon_name, Styles.COLOR_TEXT_SECONDARY, 16)
        if pixmap is None:
            return
        y = _SortableItemDelegate._pixmap_top(pixmap, center_y)
        painter.drawPixmap(rect.left() + 44, y, pixmap)

    @staticmethod
    def _draw_text(
        painter: QPainter,
        rect: QRect,
        index,
        base_font: QFont | None = None,
    ) -> None:
        title = index.data(_TITLE_ROLE) or ""
        description = index.data(_DESCRIPTION_ROLE) or ""
        text_left = rect.left() + 74
        text_width = max(0, rect.right() - text_left - 16)

        title_font = QFont(base_font or painter.font())
        title_font.setPixelSize(13)
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QPen(QColor(Styles.COLOR_TEXT_PRIMARY)))
        title_rect = _SortableItemDelegate._title_rect(rect)
        painter.drawText(
            title_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                str(title), Qt.TextElideMode.ElideRight, text_width
            ),
        )

        desc_font = QFont(base_font or painter.font())
        desc_font.setPixelSize(11)
        desc_font.setWeight(QFont.Weight.Normal)
        painter.setFont(desc_font)
        painter.setPen(QPen(QColor(Styles.COLOR_TEXT_SECONDARY)))
        desc_rect = rect.adjusted(text_left - rect.left(), 30, -16, -8)
        painter.drawText(
            desc_rect,
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                str(description), Qt.TextElideMode.ElideRight, text_width
            ),
        )


class SortableItemList(QListWidget):
    """A reusable list whose rows reorder smoothly from the grip handle."""

    order_changed = pyqtSignal(list)
    drag_finished = pyqtSignal()
    offsets_settled = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SortableItemList")
        self._drag_source_row: int | None = None
        self._drop_row: int | None = None
        self._drag_active = False
        self._press_on_handle = False
        self._press_row: int | None = None
        self._press_pos = QPoint()
        self._hover_suppressed = False
        self._offsets: list[float] = []
        self._offset_animation: QAbstractAnimation | None = None
        self._autoscroll_delta = 0
        self._autoscroll_timer = QTimer(self)
        self._autoscroll_timer.setInterval(
            Motion.interval(MotionInterval.AUTOSCROLL)
        )
        self._autoscroll_timer.timeout.connect(self._autoscroll_step)

        self.setFrameShape(QFrame.Shape.NoFrame)
        self._item_delegate = _SortableItemDelegate(self)
        self.setItemDelegate(self._item_delegate)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(False)
        self.setDragDropOverwriteMode(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setUniformItemSizes(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSpacing(0)
        # Native item-view autoscroll fights the eased timer below.
        self.setAutoScroll(False)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        # One wheel notch moves exactly one row, eased by the shared router.
        SmoothScroll(self, step=self.row_height())

    # ------------------------------------------------------------------
    # Rendering hooks
    # ------------------------------------------------------------------
    def row_height(self) -> int:
        """Row height for delegates, offsets, and wheel scrolling."""
        return _ROW_HEIGHT

    def paint_row(
        self,
        painter: QPainter,
        rect: QRect,
        index,
        hovered: bool,
        base_font: QFont | None = None,
    ) -> None:
        """Paint row content; subclasses can replace the default layout."""
        leading_center = rect.center().y()
        _SortableItemDelegate._draw_handle(painter, rect, hovered, leading_center)
        _SortableItemDelegate._draw_icon(
            painter,
            rect,
            leading_center,
            index.data(_ICON_ROLE) or "",
        )
        _SortableItemDelegate._draw_text(painter, rect, index, base_font)

    def handle_contains(self, row: int, position: QPoint) -> bool:
        """Return True when a press at ``position`` should begin a drag."""
        return row >= 0 and position.x() <= _HANDLE_WIDTH

    def _on_drag_started(self) -> None:
        """Hook for subclasses that need to change visuals during a drag."""
        return

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------
    def set_items(self, items: list[SortableItem]) -> None:
        self._reset_transient_state()
        self.clear()
        for item in items:
            row = QListWidgetItem(item.title)
            row.setData(_KEY_ROLE, item.key)
            row.setData(_TITLE_ROLE, item.title)
            row.setData(_DESCRIPTION_ROLE, item.description)
            row.setData(_ICON_ROLE, item.icon)
            row.setData(Qt.ItemDataRole.ToolTipRole, "Drag the grip to reorder")
            row.setData(
                Qt.ItemDataRole.AccessibleTextRole,
                f"{item.title}. {item.description}".strip(),
            )
            row.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsSelectable
                | Qt.ItemFlag.ItemIsDragEnabled
                | Qt.ItemFlag.ItemIsDropEnabled
            )
            self.addItem(row)
        self._offsets = [0.0] * self.count()
        self.verticalScrollBar().setValue(0)

    def keys(self) -> list[str]:
        return [self.item(i).data(_KEY_ROLE) for i in range(self.count())]

    def set_order(self, keys: list[str]) -> None:
        """Reorder existing rows without recreating them."""
        scroll_value = self.verticalScrollBar().value()
        self._stop_offset_animation()
        rows = {}
        while self.count():
            row = self.takeItem(0)
            rows[row.data(_KEY_ROLE)] = row
        for key in keys:
            row = rows.pop(key, None)
            if row is not None:
                self.addItem(row)
        for row in rows.values():
            self.addItem(row)
        self._offsets = [0.0] * self.count()
        self.verticalScrollBar().setValue(scroll_value)

    def move_item(self, source: int, destination: int) -> None:
        """Move one row, used by keyboard/accessibility actions and tests."""
        self._stop_offset_animation()
        self._move_row(source, destination)
        self._offsets = [0.0] * self.count()
        self.viewport().update()

    def _move_row(self, source: int, destination: int) -> None:
        if source == destination:
            return
        if not 0 <= source < self.count() or not 0 <= destination < self.count():
            return
        model = self.model()
        # QListWidget.moveRow keeps item widgets attached; take/insert would
        # delete the custom queue row and its remove button.
        target = destination + 1 if destination > source else destination
        if not model.moveRow(self.rootIndex(), source, self.rootIndex(), target):
            row = self.takeItem(source)
            if row is None:
                return
            self.insertItem(destination, row)
        row = self.item(destination)
        if row is not None:
            self.setCurrentItem(row)
        self.order_changed.emit(self.keys())

    def fit_to_contents(self) -> None:
        height = sum(self.sizeHintForRow(i) for i in range(self.count()))
        self.setFixedHeight(max(0, height + 2 * self.frameWidth()))

    def set_visible_rows(self, rows: int) -> None:
        """Cap the list height, scrolling internally when it grows."""
        if rows <= 0:
            self.fit_to_contents()
            return
        if self.count() > rows:
            self.setFixedHeight(rows * self.row_height())
        else:
            self.fit_to_contents()

    # ------------------------------------------------------------------
    # Drag and drop
    # ------------------------------------------------------------------
    @property
    def is_dragging(self) -> bool:
        return self._drag_active

    @property
    def hover_suppressed(self) -> bool:
        return self._hover_suppressed

    def is_dragged_row(self, row: int) -> bool:
        return self._drag_active and row == self._drag_source_row

    def row_offset(self, row: int) -> float:
        if 0 <= row < len(self._offsets):
            return self._offsets[row]
        return 0.0

    def _row_height(self) -> int:
        return self.sizeHintForRow(0) if self.count() else _ROW_HEIGHT

    def _base_top(self) -> int:
        """Visual top of row 0 without any in-flight shift."""
        if not self.count():
            return 0
        rect = self.visualRect(self.model().index(0, 0))
        return rect.top() - round(self.row_offset(0))

    def _gap_rect(self) -> QRect | None:
        """Slot where the dragged row will land, in viewport coordinates."""
        source = self._drag_source_row
        if source is None or self._drop_row is None:
            return None
        destination = self._drop_row - (1 if self._drop_row > source else 0)
        top = self._base_top() + destination * self._row_height()
        return QRect(4, top + 2, self.viewport().width() - 8, self._row_height() - 4)

    def _target_offsets(self, insertion: int) -> list[float]:
        source = self._drag_source_row
        if source is None:
            return [0.0] * self.count()
        height = float(self._row_height())
        offsets = [0.0] * self.count()
        for row in range(self.count()):
            if row == source:
                continue
            if source < row < insertion:
                offsets[row] = -height
            elif insertion <= row < source:
                offsets[row] = height
        return offsets

    def _animate_offsets(self, targets: list[float], *, preset=None) -> None:
        self._stop_offset_animation()
        if len(targets) != self.count():
            self._offsets = [0.0] * self.count()
            self.viewport().update()
            self.offsets_settled.emit()
            return
        start = list(self._offsets)
        if start == targets:
            self.viewport().update()
            self._emit_settled(targets)
            return
        if not Motion.should_animate():
            self._offsets = list(targets)
            self.viewport().update()
            self._emit_settled(targets)
            return

        def tween(value) -> None:
            progress = float(value)
            self._offsets = [
                begin + (end - begin) * progress
                for begin, end in zip(start, targets, strict=True)
            ]
            self.viewport().update()

        animation = Motion.animate_value(
            self,
            0.0,
            1.0,
            tween,
            preset=preset or MotionPresets.STATE,
            on_finished=lambda: self._finish_offsets(targets, animation),
        )
        if animation is None:
            self._offsets = list(targets)
            self.viewport().update()
            self._emit_settled(targets)
            return
        self._offset_animation = animation

    def _emit_settled(self, targets: list[float]) -> None:
        if all(abs(value) < 0.01 for value in targets):
            self.offsets_settled.emit()

    def _finish_offsets(
        self, targets: list[float], animation: QAbstractAnimation
    ) -> None:
        if self._offset_animation is not animation:
            return
        self._offset_animation = None
        self._offsets = list(targets)
        self.viewport().update()
        self._emit_settled(targets)

    def _stop_offset_animation(self) -> None:
        animation, self._offset_animation = self._offset_animation, None
        Motion.stop_animation(animation)

    def _reset_transient_state(self) -> None:
        self._stop_offset_animation()
        self._stop_autoscroll()
        self._drag_source_row = None
        self._drop_row = None
        self._drag_active = False
        self._press_on_handle = False
        self._press_row = None
        self._hover_suppressed = False
        self._offsets = []

    def _update_drop_target(self, position: QPoint | QPointF) -> None:
        insertion = self._drop_target(position)
        if insertion != self._drop_row:
            self._drop_row = insertion
            self._animate_offsets(
                self._target_offsets(insertion),
                preset=MotionPresets.STATE,
            )
        if isinstance(position, QPointF):
            position = position.toPoint()
        self._set_autoscroll(position.y())

    def _render_drag_pixmap(self, index) -> QPixmap:
        rect = self.visualRect(index)
        if rect.isEmpty():
            return QPixmap()
        ratio = self.viewport().devicePixelRatioF()
        pixmap = QPixmap(
            max(1, int(rect.width() * ratio)),
            max(1, int(rect.height() * ratio)),
        )
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setFont(self.font())
            option = QStyleOptionViewItem()
            option.rect = QRect(0, 0, rect.width(), rect.height())
            option.state = QStyle.StateFlag.State_Enabled
            option.font = self.font()
            self._item_delegate.paint(painter, option, index)
        finally:
            painter.end()
        return pixmap

    def startDrag(self, supported_actions) -> None:  # noqa: N802 - Qt override
        if not self._press_on_handle:
            return
        row = self._press_row
        if row is None or not 0 <= row < self.count():
            index = self.currentIndex()
        else:
            index = self.model().index(row, 0)
        if not index.isValid():
            return

        self._drag_source_row = index.row()
        self._drop_row = None
        self._hover_suppressed = True
        self._offsets = [0.0] * self.count()
        self._stop_autoscroll()
        Motion.stop(self.verticalScrollBar(), b"value")

        rect = self.visualRect(index)
        pixmap = self._render_drag_pixmap(index)
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(_DRAG_MIME, b"1")
        drag.setMimeData(mime)
        if not pixmap.isNull():
            drag.setPixmap(pixmap)
            drag.setHotSpot(self._press_pos - rect.topLeft())
        self._drag_active = True
        self._on_drag_started()
        self.viewport().update()

        QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            QApplication.restoreOverrideCursor()
            self._press_on_handle = False
            self._press_row = None
            self._stop_autoscroll()
            if self._drag_source_row is not None:
                self._cancel_drag()
            self.viewport().unsetCursor()
            self.drag_finished.emit()

    def _cancel_drag(self) -> None:
        self._drag_active = False
        self._drag_source_row = None
        self._drop_row = None
        self._hover_suppressed = True
        self._animate_offsets(
            [0.0] * self.count(),
            preset=MotionPresets.LIST_SETTLE,
        )
        self.viewport().update()

    def _drop_target(self, position: QPoint | QPointF) -> int:
        if isinstance(position, QPointF):
            position = position.toPoint()
        index = self.indexAt(position)
        if index.isValid():
            destination = index.row()
            if position.y() > self.visualRect(index).center().y():
                destination += 1
            return destination
        return self.count()

    def _set_autoscroll(self, y: int) -> None:
        margin = 28
        height = self.viewport().height()
        speed = 0
        if y < margin:
            intensity = min(1.0, (margin - y) / margin)
            speed = -(3 + 13 * intensity)
        elif y > height - margin:
            intensity = min(1.0, (y - (height - margin)) / margin)
            speed = 3 + 13 * intensity

        bar = self.verticalScrollBar()
        if bar.maximum() <= bar.minimum():
            speed = 0
        self._autoscroll_delta = int(round(speed))
        if self._autoscroll_delta and not self._autoscroll_timer.isActive():
            self._autoscroll_timer.start()
        elif not self._autoscroll_delta:
            self._autoscroll_timer.stop()

    def _stop_autoscroll(self) -> None:
        self._autoscroll_timer.stop()
        self._autoscroll_delta = 0

    def _autoscroll_step(self) -> None:
        if not self._autoscroll_delta:
            return
        bar = self.verticalScrollBar()
        value = max(
            bar.minimum(),
            min(bar.maximum(), bar.value() + self._autoscroll_delta),
        )
        if value == bar.value():
            self._stop_autoscroll()
            return
        bar.setValue(value)
        position = self.viewport().mapFromGlobal(QCursor.pos())
        self._update_drop_target(position)

    def dragEnterEvent(self, event) -> None:
        if event.source() is self and self._drag_source_row is not None:
            self._drag_active = True
            self._update_drop_target(event.position().toPoint())
            self.viewport().update()
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.source() is self and self._drag_source_row is not None:
            self._update_drop_target(event.position().toPoint())
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        super().dragMoveEvent(event)

    def dragLeaveEvent(self, event) -> None:
        self._stop_autoscroll()
        self._drop_row = None
        if self._drag_source_row is not None:
            self._animate_offsets(
                [0.0] * self.count(),
                preset=MotionPresets.STATE,
            )
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:
        source = self._drag_source_row
        if source is None or event.source() is not self:
            event.ignore()
            return

        insertion = self._drop_target(event.position().toPoint())
        self._stop_autoscroll()
        self._drop_row = None
        self._drag_active = False
        self._drag_source_row = None
        self._press_on_handle = False
        self._press_row = None
        self._hover_suppressed = True

        height = self.sizeHintForRow(0) if self.count() else _ROW_HEIGHT
        old_tops = {
            self.item(row).data(_KEY_ROLE): self.visualRect(
                self.model().index(row, 0)
            ).top()
            + self.row_offset(row)
            for row in range(self.count())
        }
        source_key = self.item(source).data(_KEY_ROLE)
        destination = insertion - (1 if insertion > source else 0)

        if destination != source:
            self._move_row(source, destination)
            base_top = self._base_top()
            initial = []
            for row in range(self.count()):
                key = self.item(row).data(_KEY_ROLE)
                if key == source_key:
                    initial.append(0.0)
                else:
                    new_top = base_top + row * height
                    initial.append(old_tops.get(key, new_top) - new_top)
            self._offsets = initial

        self._animate_offsets(
            [0.0] * self.count(),
            preset=MotionPresets.LIST_SETTLE,
        )
        self.viewport().update()
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()

    # ------------------------------------------------------------------
    # Grip affordance
    # ------------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        if event.button() != Qt.MouseButton.LeftButton:
            self._press_on_handle = False
            return
        if self._hover_suppressed:
            self._hover_suppressed = False
            self.viewport().update()
        position = event.position().toPoint()
        index = self.indexAt(position)
        self._press_row = index.row() if index.isValid() else None
        self._press_pos = position
        self._press_on_handle = (
            index.isValid()
            and self.handle_contains(index.row(), position)
        )

    def mouseMoveEvent(self, event) -> None:
        super().mouseMoveEvent(event)
        if event.buttons() & Qt.MouseButton.LeftButton:
            return
        was_suppressed = self._hover_suppressed
        self._hover_suppressed = False
        position = event.position().toPoint()
        if was_suppressed:
            self.viewport().update()
        over_handle = (
            self.indexAt(position).isValid()
            and self.handle_contains(self.indexAt(position).row(), position)
        )
        self.viewport().setCursor(
            Qt.CursorShape.OpenHandCursor
            if over_handle
            else Qt.CursorShape.ArrowCursor
        )

    def mouseReleaseEvent(self, event) -> None:
        self._press_on_handle = False
        self._press_row = None
        super().mouseReleaseEvent(event)

    def leaveEvent(self, event) -> None:
        self.viewport().unsetCursor()
        super().leaveEvent(event)

    # ------------------------------------------------------------------
    # Painting
    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._drag_active or self._drop_row is None:
            return
        gap = self._gap_rect()
        if gap is None or not gap.intersects(self.viewport().rect()):
            return

        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        fill = QColor(Styles.COLOR_ACCENT)
        fill.setAlphaF(0.10)
        border = QColor(Styles.COLOR_ACCENT)
        border.setAlphaF(0.55)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(gap, 8, 8)
        pen = QPen(border)
        pen.setWidthF(1.0)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(gap.adjusted(0, 0, -1, -1), 8, 8)
        painter.end()
