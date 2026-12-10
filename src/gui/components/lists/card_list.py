# SPDX-License-Identifier: GPL-3.0-only
"""Reorderable and selectable vertical container of ``Card`` widgets."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import QAbstractAnimation, QEvent, QPoint, QPointF, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from src.gui.components.display.card import CARD_DRAG_MIME, Card, CardGroup
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets
from src.gui.theme.motion import animate_list_offsets


def _rgba(hex_color: str, alpha: float) -> QColor:
    color = QColor(hex_color)
    color.setAlphaF(alpha)
    return color


class CardList(QWidget):
    """Vertical stack of ``Card`` widgets with SortableItemList-style drag animations."""

    order_changed = pyqtSignal(list)
    selection_changed = pyqtSignal(list)
    card_clicked = pyqtSignal(str)
    offsets_settled = pyqtSignal()

    def __init__(
        self,
        *,
        selection_mode: str = "single",
        reorderable: bool = True,
        spacing: int = 10,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._reorderable = bool(reorderable)
        self._spacing = max(0, int(spacing))
        self._cards: list[Card] = []
        self._id_to_index: dict[str, int] = {}
        self._resting_rects: list[QRect] = []
        self._offsets: list[float] = []
        self._drag_source_row: int | None = None
        self._drop_row: int | None = None
        self._drag_active = False
        self._relayouting = False
        self._offset_animation: QAbstractAnimation | None = None

        self._group = CardGroup(mode=selection_mode, parent=self)
        self._group.selection_changed.connect(self.selection_changed.emit)
        self._group.card_clicked.connect(self.card_clicked.emit)

        self.setObjectName("CardList")
        Styles.apply_transparent(self, borderless=False)
        self.setAcceptDrops(self._reorderable)

    @property
    def group(self) -> CardGroup:
        return self._group

    def add_card(self, card: Card) -> Card:
        card.setParent(self)
        if self._reorderable:
            card.set_draggable(True)
            card.drag_started.connect(self._on_card_drag_started)
            card.drag_finished.connect(self._on_card_drag_finished)
        self._cards.append(card)
        self._offsets.append(0.0)
        self._group.add_card(card)
        card.show()
        self._relayout()
        return card

    def cards(self) -> list[Card]:
        return list(self._cards)

    def card_ids(self) -> list[str]:
        return [card.card_id for card in self._cards]

    def selected_ids(self) -> list[str]:
        return self._group.selected_ids()

    def set_selected_ids(self, ids: Iterable[str]) -> None:
        self._group.set_selected_ids(ids)

    def move_card(self, card_id: str, target_index: int) -> bool:
        """Move ``card_id`` to ``target_index`` (post-removal index) and emit order."""
        current_index = self._index_of_id(card_id)
        if current_index is None:
            return False
        clamped = max(0, min(len(self._cards), int(target_index)))
        if clamped > current_index:
            clamped -= 1
        if clamped == current_index:
            return False

        self._cards.insert(clamped, self._cards.pop(current_index))
        self._relayout()
        self.order_changed.emit(self.card_ids())
        return True

    def remove_card(self, card: Card) -> None:
        """Remove a card cleanly from the stack and its selection group."""
        idx = self._index_of_id(card.card_id)
        if idx is None:
            return
        self._stop_offset_animation()
        self._cards.pop(idx)
        self._offsets.pop(idx)
        self._group.remove_card(card)
        card.setParent(None)
        card.deleteLater()
        self._relayout()

    def clear(self) -> None:
        """Remove all cards cleanly without quadratic re-layouts."""
        self._stop_offset_animation()
        cards = list(self._cards)
        self._cards.clear()
        self._id_to_index.clear()
        self._resting_rects.clear()
        self._offsets.clear()
        self._group.clear()
        for card in cards:
            card.setParent(None)
            card.deleteLater()
        self._relayout()

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        rects = self._compute_resting_rects()
        total_h = rects[-1].bottom() + 1 if rects else 0
        return QSize(max(240, self.width()), total_h)

    def minimumSizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.sizeHint()

    # ------------------------------------------------------------------
    # Geometry & Offset Animation (mirrors SortableItemList physics)
    # ------------------------------------------------------------------
    def _compute_resting_rects(self) -> list[QRect]:
        width = max(120, self.width())
        rects: list[QRect] = []
        y = 0
        for card in self._cards:
            h = card.heightForWidth(width) if card.hasHeightForWidth() else card.sizeHint().height()
            h = max(card.minimumHeight(), max(32, h))
            if card.maximumHeight() < 16777215:
                h = min(h, card.maximumHeight())
            rects.append(QRect(0, y, width, h))
            y += h + self._spacing
        return rects

    def _relayout(self) -> None:
        if self._relayouting:
            return
        self._relayouting = True
        try:
            self._id_to_index = {card.card_id: idx for idx, card in enumerate(self._cards)}
            self._resting_rects = self._compute_resting_rects()
            if len(self._offsets) != len(self._cards):
                self._offsets = [0.0] * len(self._cards)
            total_h = self._resting_rects[-1].bottom() + 1 if self._resting_rects else 0
            self.setMinimumHeight(total_h)
            self.updateGeometry()
            for idx, (card, rect) in enumerate(zip(self._cards, self._resting_rects, strict=True)):
                offset = self._offsets[idx] if idx < len(self._offsets) else 0.0
                card.setGeometry(rect.x(), round(rect.y() + offset), rect.width(), rect.height())
                hidden = self._drag_active and idx == self._drag_source_row
                if card.isVisible() == hidden:
                    card.setVisible(not hidden)
            self.update()
        finally:
            self._relayouting = False

    def _apply_offsets(self) -> None:
        for idx, (card, rect) in enumerate(zip(self._cards, self._resting_rects, strict=True)):
            offset = self._offsets[idx] if idx < len(self._offsets) else 0.0
            card.move(rect.x(), round(rect.y() + offset))
            hidden = self._drag_active and idx == self._drag_source_row
            if card.isVisible() == hidden:
                card.setVisible(not hidden)
        self.update()

    def _stop_offset_animation(self) -> None:
        animation, self._offset_animation = self._offset_animation, None
        Motion.stop_animation(animation)

    def _animate_offsets(self, targets: list[float], *, preset=None, reveal_row: int | None = None) -> None:
        self._stop_offset_animation()
        if len(targets) != len(self._cards):
            self._offsets = [0.0] * len(self._cards)
            self._apply_offsets()
            self.offsets_settled.emit()
            return
        start = list(self._offsets)

        def _step(offsets: list[float]) -> None:
            self._offsets = offsets
            self._apply_offsets()

        def _done() -> None:
            self._offset_animation = None
            self._offsets = list(targets)
            if reveal_row is not None and 0 <= reveal_row < len(self._cards):
                self._cards[reveal_row].show()
            self._apply_offsets()
            if all(abs(value) < 0.01 for value in targets):
                self.offsets_settled.emit()

        self._offset_animation = animate_list_offsets(
            self,
            start,
            targets,
            on_step=_step,
            on_finished=_done,
            preset=preset or MotionPresets.STATE,
        )

    def _gap_rect(self) -> QRect | None:
        source = self._drag_source_row
        if source is None or self._drop_row is None or not (0 <= source < len(self._resting_rects)):
            return None
        source_h = self._resting_rects[source].height()
        destination = self._drop_row - (1 if self._drop_row > source else 0)
        top = 0
        ordered_others = [idx for idx in range(len(self._resting_rects)) if idx != source]
        for slot_pos, other_idx in enumerate(ordered_others):
            if slot_pos >= destination:
                break
            top += self._resting_rects[other_idx].height() + self._spacing
        return QRect(0, top, max(1, self.width()), source_h)

    def _drop_target(self, position: QPoint | QPointF) -> int:
        y = position.y() if isinstance(position, QPointF) else float(position.y())
        for idx, rect in enumerate(self._resting_rects):
            if y < rect.center().y():
                return idx
        return len(self._cards)

    def _target_offsets(self, insertion: int) -> list[float]:
        source = self._drag_source_row
        if source is None or not (0 <= source < len(self._resting_rects)):
            return [0.0] * len(self._cards)
        stride = float(self._resting_rects[source].height() + self._spacing)
        offsets = [0.0] * len(self._cards)
        for idx in range(len(self._cards)):
            if idx == source:
                continue
            if source < idx < insertion:
                offsets[idx] = -stride
            elif insertion <= idx < source:
                offsets[idx] = stride
        return offsets

    def _update_drop_target(self, position: QPoint | QPointF) -> None:
        insertion = self._drop_target(position)
        if insertion != self._drop_row:
            self._drop_row = insertion
            self._animate_offsets(self._target_offsets(insertion), preset=MotionPresets.STATE)
            self.update()

    # ------------------------------------------------------------------
    # Drag Lifecycle & Qt Events
    # ------------------------------------------------------------------
    def _index_of_id(self, card_id: str) -> int | None:
        idx = self._id_to_index.get(card_id)
        if idx is not None and 0 <= idx < len(self._cards) and self._cards[idx].card_id == card_id:
            return idx
        self._id_to_index = {card.card_id: i for i, card in enumerate(self._cards)}
        return self._id_to_index.get(card_id)

    def _on_card_drag_started(self, card_id: str) -> None:
        idx = self._index_of_id(card_id)
        if idx is None:
            return
        self._resting_rects = self._compute_resting_rects()
        self._drag_source_row = idx
        self._drop_row = None
        self._drag_active = True
        self._offsets = [0.0] * len(self._cards)
        self._cards[idx].hide()
        self.update()

    def _on_card_drag_finished(self, _card_id: str) -> None:
        if self._drag_active or self._drag_source_row is not None:
            self._cancel_drag()

    def _cancel_drag(self) -> None:
        source = self._drag_source_row
        self._drag_active = False
        self._drag_source_row = None
        self._drop_row = None
        self._animate_offsets(
            [0.0] * len(self._cards),
            preset=MotionPresets.LIST_SETTLE,
            reveal_row=source,
        )

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._reorderable and event.mimeData().hasFormat(CARD_DRAG_MIME):
            if self._drag_source_row is None:
                raw_id = bytes(event.mimeData().data(CARD_DRAG_MIME)).decode("utf-8", errors="ignore")
                self._resting_rects = self._compute_resting_rects()
                self._drag_source_row = self._index_of_id(raw_id)
            if self._drag_source_row is not None:
                self._drag_active = True
                self._update_drop_target(event.position())
                event.setDropAction(Qt.DropAction.MoveAction)
                event.accept()
                return
        event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self._reorderable and self._drag_active and event.mimeData().hasFormat(CARD_DRAG_MIME):
            self._update_drop_target(event.position())
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            return
        event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._drop_row = None
        if self._drag_source_row is not None:
            self._animate_offsets([0.0] * len(self._cards), preset=MotionPresets.STATE)
        self.update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt override
        source = self._drag_source_row
        if not self._reorderable or source is None or not event.mimeData().hasFormat(CARD_DRAG_MIME):
            event.ignore()
            return

        if not self._resting_rects or len(self._resting_rects) != len(self._cards):
            self._resting_rects = self._compute_resting_rects()

        insertion = self._drop_target(event.position())
        old_tops = {
            card.card_id: self._resting_rects[idx].top()
            + (self._offsets[idx] if idx < len(self._offsets) else 0.0)
            for idx, card in enumerate(self._cards)
        }
        source_card = self._cards[source]
        destination = max(0, min(len(self._cards) - 1, insertion - (1 if insertion > source else 0)))

        self._drag_active = False
        self._drag_source_row = None
        self._drop_row = None

        moved = destination != source
        if moved:
            self._cards.insert(destination, self._cards.pop(source))
            self._id_to_index = {card.card_id: i for i, card in enumerate(self._cards)}
            self._resting_rects = self._compute_resting_rects()
            self._offsets = [
                0.0
                if card is source_card
                else old_tops.get(card.card_id, rect.top()) - rect.top()
                for card, rect in zip(self._cards, self._resting_rects, strict=True)
            ]
        else:
            self._offsets = [0.0] * len(self._cards)

        source_card.show()
        self._apply_offsets()
        self._animate_offsets([0.0] * len(self._cards), preset=MotionPresets.LIST_SETTLE)
        if moved:
            self.order_changed.emit(self.card_ids())
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()

    def event(self, event) -> bool:
        result = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest and not self._drag_active:
            self._relayout()
        return result

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().paintEvent(event)
        if not self._drag_active or self._drop_row is None:
            return
        gap = self._gap_rect()
        if gap is None or not gap.intersects(self.rect()):
            return

        source_card = (
            self._cards[self._drag_source_row]
            if self._drag_source_row is not None and 0 <= self._drag_source_row < len(self._cards)
            else None
        )
        radius = float(source_card.resolved_radius() if source_card is not None else 10)
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(_rgba(Styles.COLOR_ACCENT, 0.10))
            painter.drawRoundedRect(gap, radius, radius)
            pen = QPen(_rgba(Styles.COLOR_ACCENT, 0.55))
            pen.setWidthF(1.0)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(gap.adjusted(0, 0, -1, -1), radius, radius)
        finally:
            painter.end()
