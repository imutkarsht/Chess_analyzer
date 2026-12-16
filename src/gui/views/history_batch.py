# SPDX-License-Identifier: GPL-3.0-only
"""History widgets for the batch-analysis workflow."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from PyQt6 import sip
from PyQt6.QtCore import QPoint, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.backend.models.analysis_batch import (
    BATCH_CANCELLED,
    BATCH_COMPLETED,
    BATCH_FAILED,
    BATCH_PAUSED,
    BATCH_RUNNING,
    AnalysisBatch,
)
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    ElidedLabel,
    IconLabel,
    Label,
    MiniBar,
    SortableItem,
    SortableItemList,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.i18n import tr
from src.utils.format_utils import format_clock


@dataclass(frozen=True)
class UpNextEntry:
    """One pending queue row shown in the card's reorderable list."""

    game_id: str
    label: str
    moves: int
    eta_seconds: float | None = None
    number: int = 0


_ENTRY_ROLE = Qt.ItemDataRole.UserRole + 10


class BatchSelectionBar(Card):
    """Selection count and page/clear actions shown in History bulk mode."""

    select_page_requested = pyqtSignal()
    clear_requested = pyqtSignal()
    exit_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(
            variant=CardVariant.ELEVATED,
            size=CardSize.COMPACT,
            orientation="horizontal",
            padding=(14, 8),
            spacing=10,
            radius=10,
            object_name="BatchSelectionBar",
            parent=parent,
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout = self.body_layout
        layout.setSpacing(10)

        self.count_label = Label(
            tr("history.batch.selected_count", count=0),
            role=TextRole.BODY_STRONG,
            weight=600,
        )
        layout.addWidget(self.count_label)
        layout.addStretch()

        self.btn_select_page = Button(
            tr("history.batch.select_page_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("history.batch.select_page_tooltip"),
            on_click=lambda: self.select_page_requested.emit(),
        )
        self.btn_select_page.setAccessibleName(tr("history.batch.select_page_a11y"))
        layout.addWidget(self.btn_select_page)

        self.btn_clear = Button(
            tr("history.batch.clear_selection_btn"),
            ButtonVariant.LINK,
            ButtonSize.SM,
            tooltip=tr("history.batch.clear_selection_tooltip"),
            on_click=lambda: self.clear_requested.emit(),
        )
        self.btn_clear.setAccessibleName(tr("history.batch.clear_selection_a11y"))
        layout.addWidget(self.btn_clear)

        self.btn_exit = Button(
            tr("empty.history.exit_selection"),
            ButtonVariant.LINK,
            ButtonSize.SM,
            tooltip=tr("history.batch.exit_selection_tooltip"),
            on_click=lambda: self.exit_requested.emit(),
        )
        self.btn_exit.setAccessibleName(tr("history.batch.exit_selection_tooltip"))
        layout.addWidget(self.btn_exit)

        self.set_count(0)
        self.refresh_styles()

    def set_count(self, count: int) -> None:
        count = max(0, int(count))
        self.count_label.setText(tr("history.batch.selected_count", count=f"{count:,}"))
        self.btn_clear.setEnabled(count > 0)

    def set_page_available(self, available: bool) -> None:
        self.btn_select_page.setEnabled(bool(available))

    def refresh_styles(self) -> None:
        """Selection-bar chrome is owned by Card; repaint cleans live tokens."""
        super().refresh_styles()


class _QueueRow(QWidget):
    """One draggable Up next row with a remove action."""

    remove_requested = pyqtSignal(str)
    drag_requested = pyqtSignal(str)

    def __init__(self, number: int, entry: UpNextEntry, parent=None):
        super().__init__(parent)
        self.entry = entry
        self._drag_start = None
        self.setFixedHeight(42)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 6, 8, 6)
        layout.setSpacing(10)

        self.number_label = Label(
            str(entry.number or number), role=TextRole.MICRO, tone=TextTone.MUTED
        )
        self.number_label.setFixedWidth(18)
        layout.addWidget(self.number_label)

        name = ElidedLabel(entry.label, role=TextRole.BODY, weight=600)
        name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(name, 1)

        moves = Label(
            tr("dialog.load_game.moves_count_raw", count=entry.moves)
            if entry.moves
            else "—",
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        layout.addWidget(moves)

        self.eta_label = Label(
            f"~{format_clock(entry.eta_seconds, pad_minutes=True, round_seconds=True)}"
            if entry.eta_seconds is not None
            else "—",
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        self.eta_label.setMinimumWidth(58)
        self.eta_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        layout.addWidget(self.eta_label)

        handle = IconLabel(size=16)
        handle.set_icon("grip-vertical")
        handle.setToolTip(tr("history.batch.drag_to_reorder"))
        handle.setCursor(Qt.CursorShape.OpenHandCursor)
        layout.addWidget(handle)

        self.remove_button = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="times",
            icon_position="only",
            tooltip=tr("history.batch.remove_tooltip"),
            on_click=lambda: self.remove_requested.emit(self.entry.game_id),
        )
        self.remove_button.setFixedSize(24, 24)
        self.remove_button.setAccessibleName(tr("history.batch.remove_a11y"))
        layout.addWidget(self.remove_button)

        for child in (self.number_label, name, self.eta_label, moves, handle):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_number(self, number: int) -> None:
        self.number_label.setText(str(number))

    def set_eta(self, eta_seconds: float | None) -> None:
        self.eta_label.setText(
            f"~{format_clock(eta_seconds, pad_minutes=True, round_seconds=True)}"
            if eta_seconds is not None
            else "—"
        )

    def mousePressEvent(self, event):
        if sip.isdeleted(self):
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if sip.isdeleted(self):
            return
        if (
            self._drag_start is not None
            and event.buttons() & Qt.MouseButton.LeftButton
            and (event.position().toPoint() - self._drag_start).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._drag_start = None
            self.drag_requested.emit(self.entry.game_id)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if sip.isdeleted(self):
            return
        self._drag_start = None
        super().mouseReleaseEvent(event)

    def refresh_styles(self) -> None:
        """Row chrome is global; the remove button self-refreshes."""
        return


class _ReorderList(SortableItemList):
    """Animated internal-move list used by the Up next section."""

    drag_settled = pyqtSignal()
    remove_requested = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BatchUpNextList")
        self._row_widgets: dict[str, _QueueRow] = {}
        self._drag_hidden = False
        self.offsets_settled.connect(self._show_row_widgets)

    def row_height(self) -> int:
        return 42

    def handle_contains(self, row: int, position: QPoint) -> bool:
        """The queue grip sits at the right, before the remove action."""
        return row >= 0 and position.x() >= self.viewport().width() - 64

    def _on_drag_started(self) -> None:
        self._drag_hidden = True
        for widget in self._row_widgets.values():
            widget.hide()

    def _show_row_widgets(self) -> None:
        if self.is_dragging:
            return
        for widget in self._row_widgets.values():
            widget.show()
        if self._drag_hidden:
            self._drag_hidden = False
            self.drag_settled.emit()

    def set_entries(self, entries: list[UpNextEntry]) -> None:
        self._row_widgets.clear()
        super().set_items(
            [SortableItem(entry.game_id, entry.label) for entry in entries]
        )
        for row, entry in enumerate(entries):
            item = self.item(row)
            if item is None:
                continue
            item.setData(_ENTRY_ROLE, entry)
            widget = _QueueRow(row + 1, entry)
            widget.remove_requested.connect(self.remove_requested.emit)
            widget.drag_requested.connect(self.begin_drag)
            self.setItemWidget(item, widget)
            self._row_widgets[entry.game_id] = widget
        self._show_row_widgets()

    def remove_entry(self, game_id: str) -> None:
        for row in range(self.count()):
            item = self.item(row)
            if item is None or item.data(Qt.ItemDataRole.UserRole) != game_id:
                continue
            widget = self.itemWidget(item)
            self.takeItem(row)
            self._row_widgets.pop(game_id, None)
            if widget is not None:
                widget.deleteLater()
            return

    def _render_drag_pixmap(self, index):
        widget = self.itemWidget(self.item(index.row()))
        if isinstance(widget, _QueueRow):
            return widget.grab()
        return super()._render_drag_pixmap(index)

    def begin_drag(self, game_id: str) -> None:
        for row in range(self.count()):
            item = self.item(row)
            if item is None or item.data(Qt.ItemDataRole.UserRole) != game_id:
                continue
            self.setCurrentItem(item)
            rect = self.visualRect(self.model().index(row, 0))
            self._press_row = row
            self._press_pos = QPoint(
                rect.right() - 40,
                rect.center().y(),
            )
            self._press_on_handle = True
            self.startDrag(Qt.DropAction.MoveAction)
            return

    def paint_row(
        self,
        painter: QPainter,
        rect,
        index,
        hovered: bool,
        base_font: QFont | None = None,
    ) -> None:
        entry = index.data(_ENTRY_ROLE)
        if not isinstance(entry, UpNextEntry):
            super().paint_row(painter, rect, index, hovered, base_font)
            return

        painter.save()
        base = QFont(base_font or painter.font())
        muted = QColor(Styles.COLOR_TEXT_MUTED)
        secondary = QColor(Styles.COLOR_TEXT_SECONDARY)
        primary = QColor(Styles.COLOR_TEXT_PRIMARY)

        number_font = QFont(base)
        number_font.setPixelSize(ThemeManager.scaled_px(11))
        painter.setFont(number_font)
        painter.setPen(QPen(muted))
        painter.drawText(
            rect.adjusted(12, 0, 0, 0),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            str(entry.number or index.row() + 1),
        )

        remove_left = rect.right() - 8 - 24
        grip_left = remove_left - 10 - 16
        eta_right = grip_left - 10
        eta_left = eta_right - 58
        moves_right = eta_left - 10
        moves_left = moves_right - 72
        title_left = rect.left() + 40
        title_right = moves_left - 10

        title_font = QFont(base)
        title_font.setPixelSize(ThemeManager.scaled_px(13))
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(QPen(primary))
        title_width = max(10, title_right - title_left)
        painter.drawText(
            rect.adjusted(
                title_left - rect.left(),
                0,
                -(rect.right() - title_right),
                0,
            ),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            painter.fontMetrics().elidedText(
                entry.label, Qt.TextElideMode.ElideRight, title_width
            ),
        )

        meta_font = QFont(base)
        meta_font.setPixelSize(ThemeManager.scaled_px(11))
        painter.setFont(meta_font)
        painter.setPen(QPen(muted))
        moves_text = (
            tr("dialog.load_game.moves_count_raw", count=entry.moves)
            if entry.moves
            else "—"
        )
        painter.drawText(
            rect.adjusted(
                moves_left - rect.left(),
                0,
                -(rect.right() - moves_right),
                0,
            ),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            moves_text,
        )
        eta_text = (
            f"~{format_clock(entry.eta_seconds, pad_minutes=True, round_seconds=True)}"
            if entry.eta_seconds is not None
            else "—"
        )
        painter.drawText(
            rect.adjusted(
                eta_left - rect.left(),
                0,
                -(rect.right() - eta_right),
                0,
            ),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            eta_text,
        )

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(secondary if hovered else muted)
        center_y = rect.center().y()
        for column in (0, 1):
            x = grip_left + 3 + column * 6
            for dot in (-1, 0, 1):
                painter.drawEllipse(x, center_y + dot * 5 - 2, 3, 3)

        # Keep the remove affordance visible while the row widgets are hidden
        # during a drag; the real button returns after the settle.
        x_pen = QPen(secondary if hovered else muted)
        x_pen.setWidthF(1.4)
        x_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(x_pen)
        remove_center_x = remove_left + 12
        for delta in (-4, 4):
            painter.drawLine(
                remove_center_x + delta,
                center_y - 4,
                remove_center_x - delta,
                center_y + 4,
            )
        painter.restore()


class BatchQueueCard(Card):
    """Polished status card for the one persisted batch-analysis queue."""

    pause_requested = pyqtSignal()
    resume_requested = pyqtSignal()
    cancel_requested = pyqtSignal()
    dismiss_requested = pyqtSignal()
    collapse_requested = pyqtSignal()
    reorder_requested = pyqtSignal(object)
    remove_requested = pyqtSignal(str)
    up_next_refresh_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(
            variant=CardVariant.SUBTLE,
            size=CardSize.LG,
            padding=(20, 16),
            spacing=14,
            radius=12,
            max_width=760,
            accent_stripe=True,
            object_name="BatchQueueCard",
            parent=parent,
        )
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._active_label = ""
        self._move_current = 0
        self._move_total = 0
        self._game_eta_seconds: float | None = None
        self._game_elapsed_seconds = 0.0
        self._elapsed_seconds = 0.0
        self._eta_seconds: float | None = None
        self._depth: int | None = None
        self._state = ""
        self._populating_up_next = False
        self._up_next: list[UpNextEntry] = []
        self._pending_up_next: list[UpNextEntry] | None = None
        self._up_next_dirty = False

        root = self.body_layout
        root.setSpacing(14)

        # Header: status dot, title, state, actions.
        header = QHBoxLayout()
        header.setSpacing(8)
        dot = Label("●", role=TextRole.BODY, tone=TextTone.ACCENT)
        header.addWidget(dot)
        self.title_label = Label(
            tr("history.batch.title"), role=TextRole.BODY_LARGE, weight=700
        )
        header.addWidget(self.title_label)
        self.state_badge = StatusBadge("", TextTone.MUTED, font_size=11)
        header.addWidget(self.state_badge)
        header.addStretch()

        self.btn_pause = Button(
            tr("history.batch.pause_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.MD,
            icon="pause",
            tooltip=tr("history.batch.pause_tooltip"),
            on_click=lambda: self.pause_requested.emit(),
        )
        self.btn_pause.setAccessibleName(tr("history.batch.pause_a11y"))
        header.addWidget(self.btn_pause)

        self.btn_resume = Button(
            tr("action.resume"),
            ButtonVariant.PRIMARY,
            ButtonSize.MD,
            icon="play",
            tooltip=tr("history.batch.resume_tooltip"),
            on_click=lambda: self.resume_requested.emit(),
        )
        self.btn_resume.setAccessibleName(tr("history.batch.resume_a11y"))
        header.addWidget(self.btn_resume)

        self.btn_dismiss = Button(
            tr("history.batch.dismiss_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.MD,
            tooltip=tr("history.batch.dismiss_tooltip"),
            on_click=lambda: self.dismiss_requested.emit(),
        )
        self.btn_dismiss.setAccessibleName(tr("history.batch.dismiss_tooltip"))
        header.addWidget(self.btn_dismiss)

        self.btn_collapse = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.MD,
            icon="chevron-up",
            icon_position="only",
            tooltip=tr("history.batch.collapse_tooltip"),
            on_click=lambda: self.collapse_requested.emit(),
        )
        self.btn_collapse.setAccessibleName(tr("history.batch.collapse_tooltip"))
        self.btn_collapse.setFixedSize(36, 36)
        header.addWidget(self.btn_collapse)

        self.btn_cancel = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.MD,
            icon="times",
            icon_position="only",
            tooltip=tr("history.batch.cancel_tooltip"),
            on_click=lambda: self.cancel_requested.emit(),
        )
        self.btn_cancel.setAccessibleName(tr("history.batch.cancel_tooltip"))
        self.btn_cancel.setFixedSize(36, 36)
        header.addWidget(self.btn_cancel)
        root.addLayout(header)

        # Four summary tiles.
        stats = QHBoxLayout()
        stats.setSpacing(10)
        self.progress_value = self._add_stat_tile(stats, tr("history.batch.tile.progress"))
        self.elapsed_value = self._add_stat_tile(stats, tr("history.batch.tile.elapsed"))
        self.eta_value = self._add_stat_tile(stats, tr("history.batch.tile.eta"))
        self.finish_value = self._add_stat_tile(stats, tr("history.batch.tile.finishes_at"))
        root.addLayout(stats)

        # Whole-batch progress.
        overall_row = QHBoxLayout()
        overall_row.setSpacing(8)
        overall_row.addWidget(
            Label(tr("history.batch.overall"), role=TextRole.BODY, tone=TextTone.SECONDARY)
        )
        overall_row.addStretch()
        self.overall_percent = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        overall_row.addWidget(self.overall_percent)
        root.addLayout(overall_row)
        self.overall_bar = MiniBar(height=8, radius=4)
        self.overall_bar.setAccessibleName(tr("history.batch.progress_a11y"))
        root.addWidget(self.overall_bar)

        # Current game panel.
        self.current_panel = Card(
            variant=CardVariant.ELEVATED,
            size=CardSize.SM,
            padding=(14, 12),
            spacing=8,
            radius=10,
            active=True,
            object_name="BatchCurrentGame",
        )
        current_layout = self.current_panel.body_layout
        current_layout.setSpacing(8)

        current_head = QHBoxLayout()
        current_head.setSpacing(8)
        self.game_title = ElidedLabel("", role=TextRole.BODY_LARGE, weight=700)
        self.game_title.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        current_head.addWidget(self.game_title, 1)
        self.game_position = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        current_head.addWidget(self.game_position)
        current_layout.addLayout(current_head)

        move_head = QHBoxLayout()
        move_head.setSpacing(8)
        self.move_label = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        self.move_label.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        move_head.addWidget(self.move_label, 1)
        self.move_percent = Label("", role=TextRole.CAPTION, tone=TextTone.SECONDARY)
        move_head.addWidget(self.move_percent)
        current_layout.addLayout(move_head)

        self.move_bar = MiniBar(height=6, radius=3)
        self.move_bar.setAccessibleName(tr("history.batch.move_progress_a11y"))
        current_layout.addWidget(self.move_bar)

        self.game_meta = ElidedLabel("", role=TextRole.MICRO, tone=TextTone.MUTED)
        self.game_meta.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
        )
        current_layout.addWidget(self.game_meta)
        root.addWidget(self.current_panel)

        # Up next, with drag reorder.
        self.up_next_container = QWidget()
        Styles.apply_transparent(self.up_next_container)
        up_next_layout = QVBoxLayout(self.up_next_container)
        up_next_layout.setContentsMargins(0, 0, 0, 0)
        up_next_layout.setSpacing(6)
        up_next_layout.addWidget(
            Label(tr("history.batch.up_next"), role=TextRole.BODY, tone=TextTone.SECONDARY)
        )
        self.up_next_list = _ReorderList()
        self.up_next_list.remove_requested.connect(self.remove_requested.emit)
        self.up_next_list.order_changed.connect(self._on_rows_moved)
        self.up_next_list.drag_settled.connect(self._apply_pending_up_next)
        up_next_layout.addWidget(self.up_next_list)
        root.addWidget(self.up_next_container)

        self.summary_label = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
        )
        root.addWidget(self.summary_label)

        footer = QHBoxLayout()
        footer.setSpacing(12)
        self.footer_hint = Label(
            tr("history.batch.footer_hint"),
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        footer.addWidget(self.footer_hint, 1)
        self.footer_status = Label(
            tr("history.batch.footer_status"),
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        footer.addWidget(self.footer_status)
        root.addLayout(footer)

        self.setVisible(False)
        self.refresh_styles()

    @staticmethod
    def _add_stat_tile(layout: QHBoxLayout, caption: str) -> Label:
        tile = Card(
            variant=CardVariant.ELEVATED,
            size=CardSize.COMPACT,
            padding=(12, 8),
            spacing=1,
            radius=8,
            object_name="BatchStatTile",
        )
        tile_layout = tile.body_layout
        tile_layout.setSpacing(1)
        tile_layout.addWidget(
            Label(caption, role=TextRole.MICRO, tone=TextTone.SECONDARY)
        )
        value = Label("", role=TextRole.STAT, weight=700)
        value.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        tile_layout.addWidget(value)
        layout.addWidget(tile, 1)
        return value

    def show_batch(
        self,
        batch: AnalysisBatch,
        *,
        active_label: str | None = None,
        position: int = 0,
        move_current: int = 0,
        move_total: int = 0,
        elapsed_seconds: float | None = None,
        eta_seconds: float | None = None,
        game_elapsed_seconds: float | None = None,
        depth: int | None = None,
        reveal: bool = True,
    ) -> None:
        self._state = batch.state
        if active_label is not None:
            self._active_label = active_label
        self._move_current = max(0, int(move_current))
        self._move_total = max(0, int(move_total))
        self._game_eta_seconds = None
        if game_elapsed_seconds is not None:
            self._game_elapsed_seconds = max(0.0, float(game_elapsed_seconds))
        if depth is not None:
            self._depth = int(depth)
        if elapsed_seconds is not None:
            self._elapsed_seconds = max(0.0, float(elapsed_seconds))
        elif self._elapsed_seconds <= 0:
            self._elapsed_seconds = max(0.0, float(batch.elapsed_seconds or 0.0))
        self._eta_seconds = eta_seconds
        summary = batch.summary()

        if batch.state == BATCH_RUNNING:
            self._show_running(summary, position)
        elif batch.state == BATCH_PAUSED:
            self._show_paused(summary, position)
        else:
            self._show_summary(batch.state, summary)
        self.setVisible(reveal)

    def hide_card(self) -> None:
        self.setVisible(False)
        self._state = ""
        self._up_next = []
        self._pending_up_next = None
        self.set_up_next([])

    def refresh_styles(self) -> None:
        """Card chrome is central; repaint data-driven mini bars on theme switch."""
        super().refresh_styles()
        for bar in (self.overall_bar, self.move_bar):
            bar.set_color(Styles.COLOR_ACCENT)
            bar.set_track_color(Styles.COLOR_BORDER)
            bar.refresh_styles()

    def set_up_next(self, entries: list[UpNextEntry]) -> None:
        if self.up_next_list.is_dragging:
            # Rebuilding the list while Qt is inside startDrag() deletes the
            # row widget still receiving mouse events. Apply after the drop.
            self._pending_up_next = list(entries)
            return
        old_signature = [
            (entry.game_id, entry.number, entry.moves) for entry in self._up_next
        ]
        new_signature = [
            (entry.game_id, entry.number, entry.moves) for entry in entries
        ]
        self._up_next = list(entries)
        self._up_next_dirty = True
        if not self.isVisible():
            return
        if (
            old_signature == new_signature
            and self.up_next_list.count() == len(entries)
        ):
            for row, entry in enumerate(entries):
                widget = self.up_next_list.itemWidget(self.up_next_list.item(row))
                if isinstance(widget, _QueueRow):
                    widget.set_eta(entry.eta_seconds)
            self._up_next_dirty = False
            self._update_up_next_visibility()
            return
        self._rebuild_up_next()

    def _rebuild_up_next(self) -> None:
        entries = self._up_next
        self._populating_up_next = True
        try:
            self.up_next_list.set_entries(entries)
            rows = min(3, max(1, len(entries)))
            self.up_next_list.setFixedHeight(42 * rows + 2)
        finally:
            self._populating_up_next = False
        self._up_next_dirty = False
        self._update_up_next_visibility()

    def remove_up_next(self, game_id: str) -> None:
        was_dirty = self._up_next_dirty
        self._up_next = [
            entry for entry in self._up_next if entry.game_id != game_id
        ]
        if self.up_next_list.is_dragging or not self.isVisible():
            self._up_next_dirty = True
            return
        if was_dirty:
            self._rebuild_up_next()
            return
        self.up_next_list.remove_entry(game_id)
        rows = min(3, max(1, len(self._up_next)))
        self.up_next_list.setFixedHeight(42 * rows + 2)
        numbers = sorted(entry.number for entry in self._up_next if entry.number)
        if len(numbers) != len(self._up_next):
            numbers = list(range(1, len(self._up_next) + 1))
        for row, number in enumerate(numbers):
            item = self.up_next_list.item(row)
            widget = self.up_next_list.itemWidget(item) if item is not None else None
            if isinstance(widget, _QueueRow):
                widget.set_number(number)
        self._up_next_dirty = False
        self._update_up_next_visibility()

    def _update_up_next_visibility(self) -> None:
        self.up_next_container.setVisible(
            bool(self._up_next) and self._state in (BATCH_RUNNING, BATCH_PAUSED)
        )

    def _apply_pending_up_next(self) -> None:
        if self._pending_up_next is None:
            return
        self._pending_up_next = None
        self._up_next_dirty = True
        self.up_next_refresh_requested.emit()

    def showEvent(self, event):
        super().showEvent(event)
        if self._up_next_dirty:
            self._rebuild_up_next()

    def set_timing(self, elapsed_seconds: float, eta_seconds: float | None) -> None:
        self._elapsed_seconds = max(0.0, float(elapsed_seconds))
        self._eta_seconds = eta_seconds
        self._update_stats()

    def set_move_progress(
        self,
        current: int,
        total: int,
        game_eta_seconds: float | None = None,
        game_elapsed_seconds: float | None = None,
    ) -> None:
        self._move_current = max(0, int(current))
        self._move_total = max(0, int(total))
        self._game_eta_seconds = game_eta_seconds
        if game_elapsed_seconds is not None:
            self._game_elapsed_seconds = max(0.0, float(game_elapsed_seconds))
        if self._state == BATCH_RUNNING:
            self._update_current_panel()

    def _show_running(self, summary, position: int) -> None:
        self.title_label.setText(tr("history.batch.title"))
        self.state_badge.setText(tr("history.batch.state.running"))
        self.state_badge.set_tone(TextTone.ENGINE_BUSY)
        self.state_badge.setVisible(True)
        self._update_stats()
        self._update_overall(summary)
        self.game_title.setText(self._active_label or tr("history.batch.preparing"))
        self.game_position.setText(
            tr(
                "history.batch.game_position",
                position=position or summary.processed + 1,
                total=summary.total,
            )
        )
        self._update_current_panel()
        self.current_panel.setVisible(True)
        self.up_next_container.setVisible(bool(self._up_next))
        self.summary_label.setVisible(False)
        self.footer_hint.setVisible(True)
        self.footer_status.setVisible(True)
        self._set_running_buttons()

    def _show_paused(self, summary, position: int) -> None:
        self.title_label.setText(tr("status.batch.paused"))
        self.state_badge.setText(tr("history.filter.analysis.paused"))
        self.state_badge.set_tone(TextTone.INACCURACY)
        self.state_badge.setVisible(True)
        self._update_stats()
        self._update_overall(summary)
        self.game_title.setText(self._active_label or tr("history.batch.ready_to_resume"))
        self.game_position.setText(
            tr(
                "history.batch.game_position",
                position=position or summary.processed + 1,
                total=summary.total,
            )
        )
        self._update_current_panel()
        self.current_panel.setVisible(True)
        self.up_next_container.setVisible(bool(self._up_next))
        self.summary_label.setText(_summary_text(summary))
        self.summary_label.setVisible(True)
        self.footer_hint.setVisible(False)
        self.footer_status.setVisible(False)
        self._set_paused_buttons()

    def _show_summary(self, state: str, summary) -> None:
        title_fns = {
            BATCH_COMPLETED: lambda: tr("status.batch.complete"),
            BATCH_CANCELLED: lambda: tr("status.batch.cancelled"),
            BATCH_FAILED: lambda: tr("history.batch.state.stopped"),
        }
        if state == BATCH_COMPLETED and summary.failed:
            title = tr("history.batch.state.finished_with_failures")
        else:
            title_fn = title_fns.get(state)
            title = title_fn() if title_fn is not None else tr("history.batch.state.finished")
        self.title_label.setText(title)
        self.state_badge.setVisible(False)
        self._update_stats()
        self._update_overall(summary)
        self.current_panel.setVisible(False)
        self.up_next_container.setVisible(False)
        self.summary_label.setText(_summary_text(summary))
        self.summary_label.setVisible(True)
        self.footer_hint.setVisible(False)
        self.footer_status.setVisible(False)
        self._set_summary_buttons()

    def _update_stats(self) -> None:
        total = max(0, getattr(self, "_summary_total", 0))
        processed = min(getattr(self, "_summary_processed", 0), total)
        _set_label_text(self.progress_value, f"{processed} / {total}")
        _set_label_text(
            self.elapsed_value,
            format_clock(self._elapsed_seconds, pad_minutes=True, round_seconds=True),
        )
        _set_label_text(
            self.eta_value,
            f"~{format_clock(self._eta_seconds, pad_minutes=True, round_seconds=True)}"
            if self._eta_seconds is not None
            else "—",
        )
        if self._eta_seconds is not None:
            finish = datetime.now() + timedelta(seconds=max(0, self._eta_seconds))
            _set_label_text(self.finish_value, finish.strftime("%I:%M %p").lstrip("0"))
        else:
            _set_label_text(self.finish_value, "—")

    def _update_overall(self, summary) -> None:
        self._summary_total = summary.total
        self._summary_processed = min(summary.processed, summary.total)
        total = max(1, summary.total)
        percent = round(100 * self._summary_processed / total)
        if self.overall_bar.value() != percent:
            self.overall_bar.setValue(percent)
        _set_label_text(self.overall_percent, f"{percent}%")
        self._update_stats()

    def _update_current_panel(self) -> None:
        current = min(self._move_current, self._move_total)
        percent = (
            round(100 * current / self._move_total) if self._move_total else 0
        )
        _set_label_text(
            self.move_label,
            tr("history.batch.move_progress", current=current, total=self._move_total),
        )
        _set_label_text(self.move_percent, f"{percent}%")
        if self.move_bar.value() != percent:
            self.move_bar.setValue(percent)

        parts = []
        if self._game_elapsed_seconds > 0:
            parts.append(
                tr(
                    "history.batch.meta.elapsed",
                    elapsed=format_clock(
                        self._game_elapsed_seconds,
                        pad_minutes=True,
                        round_seconds=True,
                    ),
                )
            )
        if self._game_eta_seconds is not None:
            parts.append(
                tr(
                    "history.batch.meta.left",
                    left=format_clock(
                        self._game_eta_seconds,
                        pad_minutes=True,
                        round_seconds=True,
                    ),
                )
            )
        if current > 0 and self._game_elapsed_seconds > 0:
            speed = current / max(0.001, self._game_elapsed_seconds)
            parts.append(tr("history.batch.meta.speed", speed=f"{speed:.1f}"))
        if self._depth is not None:
            parts.append(tr("history.batch.meta.depth", depth=self._depth))
        # Keep game_meta visible with fixed height so starting a new game
        # doesn't bounce BatchQueueCard height by one line between move 0 and 1.
        _set_label_text(self.game_meta, "   ·   ".join(parts))

    def _on_rows_moved(self, *_args) -> None:
        if self._populating_up_next or sip.isdeleted(self.up_next_list):
            return
        rows = []
        order = []
        for row in range(self.up_next_list.count()):
            widget = self.up_next_list.itemWidget(self.up_next_list.item(row))
            if isinstance(widget, _QueueRow):
                rows.append(widget)
                order.append(widget.entry.game_id)
        if not order:
            return
        numbers = sorted(entry.number for entry in self._up_next if entry.number)
        if len(numbers) != len(rows):
            numbers = list(range(1, len(rows) + 1))
        for row, number in zip(rows, numbers, strict=True):
            row.set_number(number)
        by_id = {entry.game_id: entry for entry in self._up_next}
        reordered = []
        for game_id, number in zip(order, numbers, strict=True):
            entry = by_id.get(game_id)
            if entry is not None:
                reordered.append(
                    UpNextEntry(
                        entry.game_id,
                        entry.label,
                        entry.moves,
                        entry.eta_seconds,
                        number,
                    )
                )
        self._up_next = reordered
        for row, entry in enumerate(reordered):
            item = self.up_next_list.item(row)
            if item is not None:
                item.setData(_ENTRY_ROLE, entry)
        self.reorder_requested.emit(order)

    def _set_running_buttons(self) -> None:
        self.btn_pause.setVisible(True)
        self.btn_pause.setEnabled(True)
        self.btn_pause.setText(tr("history.batch.pause_btn"))
        self.btn_resume.setVisible(False)
        self.btn_dismiss.setVisible(False)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)

    def _set_paused_buttons(self) -> None:
        self.btn_pause.setVisible(False)
        self.btn_resume.setVisible(True)
        self.btn_resume.setEnabled(True)
        self.btn_dismiss.setVisible(False)
        self.btn_cancel.setVisible(True)
        self.btn_cancel.setEnabled(True)

    def _set_summary_buttons(self) -> None:
        self.btn_pause.setVisible(False)
        self.btn_resume.setVisible(False)
        self.btn_dismiss.setVisible(True)
        self.btn_cancel.setVisible(False)


def _set_label_text(label: Label, text: str) -> None:
    """Skip no-op label updates so high-frequency progress ticks don't dirty layouts."""
    if label.text() != text:
        label.setText(text)


def _summary_text(summary) -> str:
    parts = []
    if summary.completed:
        parts.append(tr("history.batch.summary.completed", count=summary.completed))
    if summary.skipped:
        parts.append(tr("history.batch.summary.skipped", count=summary.skipped))
    if summary.failed:
        parts.append(tr("history.batch.summary.failed", count=summary.failed))
    if summary.paused:
        parts.append(tr("history.batch.summary.paused", count=summary.paused))
    if summary.not_started:
        parts.append(tr("history.batch.summary.not_started", count=summary.not_started))
    if summary.pending:
        parts.append(tr("history.batch.summary.remaining", count=summary.pending))
    return "  ·  ".join(parts) if parts else tr("history.batch.summary.none")



