"""Shared move-list table used by the Analysis and Explorer pages.

The two pages render different cell styles, but the table shell, row/column
mapping, selection, click routing and list lifecycle are identical. This
component owns that machinery and switches rendering modes so each page keeps
its existing look.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QIcon, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHeaderView,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.gui.analysis.moves.cell import MoveCellWidget
from src.gui.components import Card, CardSize, CardVariant
from src.gui.icons import icon_qicon
from src.gui.resources import ResourceManager
from src.gui.styles import Styles
from src.i18n import trn


class _PlainBranchDelegate(QStyledItemDelegate):
    """Paints a right-aligned branch glyph on plain Explorer cells with variations."""

    ICON_BOX = 20
    RIGHT_PAD = 4

    def __init__(self, view: MoveListView) -> None:
        super().__init__(view.table)
        self._view = view

    @classmethod
    def icon_rect(cls, cell_rect: QRect) -> QRect:
        top = cell_rect.top() + max(0, (cell_rect.height() - cls.ICON_BOX) // 2)
        left = cell_rect.right() - cls.RIGHT_PAD - cls.ICON_BOX
        return QRect(left, top, cls.ICON_BOX, cls.ICON_BOX)

    def paint(self, painter, option, index) -> None:
        super().paint(painter, option, index)
        if index.column() not in (1, 2):
            return
        move_idx = index.data(Qt.ItemDataRole.UserRole)
        if not isinstance(move_idx, int):
            return
        if self._view._variation_counts.get(move_idx, 0) <= 0:
            return
        rect = self.icon_rect(option.rect)
        icon = icon_qicon("code-branch", Styles.COLOR_ACCENT, 16)
        if not icon.isNull():
            icon.paint(painter, rect, Qt.AlignmentFlag.AlignCenter)
            return
        painter.save()
        painter.setPen(QColor(Styles.COLOR_ACCENT))
        painter.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), "⑂")
        painter.restore()


@dataclass(frozen=True, slots=True)
class MoveListEntry:
    """Display model shared by both move lists."""

    san: str
    classification: str | None = None
    move_number: int | None = None
    time_spent: float | None = None
    variation_count: int = 0


class MoveListView(QWidget):
    """Move table with an ``analysis`` (rich) and ``explorer`` (plain) mode."""

    move_selected = pyqtSignal(int)
    variation_requested = pyqtSignal(int)
    state_changed = pyqtSignal(int, int)  # current index, total moves

    def __init__(
        self,
        variant: str = "analysis",
        parent: QWidget | None = None,
        *,
        forward_navigation_keys: bool | None = None,
    ):
        super().__init__(parent)
        if variant not in {"analysis", "explorer"}:
            raise ValueError(f"Unknown move-list variant: {variant}")

        self.variant = variant
        self._rich = variant == "analysis"
        self._forward_navigation_keys = (
            self._rich if forward_navigation_keys is None else forward_navigation_keys
        )
        self.resource_manager = ResourceManager()
        self.entries: list[MoveListEntry] = []
        self.current_index = -1
        self._painted_index = -1
        self.move_widgets: dict[int, MoveCellWidget] = {}
        self.think_bars: list[MoveCellWidget] = []
        self._max_seconds = 30.0
        self._variation_counts: dict[int, int] = {}

        layout = QVBoxLayout(self)
        if self._rich:
            layout.setContentsMargins(5, 5, 5, 5)
        else:
            layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.table = self._build_table()
        self.table.setObjectName("MoveListTable" if self._rich else "ExplorerMoveTable")
        self.card: Card | None = None
        if self._rich:
            self.card = Card(
                variant=CardVariant.DEFAULT,
                size=CardSize.MD,
                padding=0,
                spacing=0,
                radius=12,
                object_name="MoveListCard",
            )
            self.card.body_layout.addWidget(self.table)
            layout.addWidget(self.card)
        else:
            layout.addWidget(self.table)

        if self._forward_navigation_keys:
            self.table.installEventFilter(self)
        if not self._rich:
            self._plain_delegate = _PlainBranchDelegate(self)
            self.table.setItemDelegate(self._plain_delegate)
            self.table.setMouseTracking(True)
            self.table.viewport().setMouseTracking(True)
            self.table.viewport().installEventFilter(self)

        self.refresh_styles()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build_table(self) -> QTableWidget:
        table = QTableWidget()
        table.setColumnCount(3)
        table.setHorizontalHeaderLabels(["#", "White", "Black"])
        table.horizontalHeader().setHighlightSections(False)
        table.verticalHeader().setVisible(False)
        table.setAlternatingRowColors(False)
        table.setShowGrid(False)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.cellClicked.connect(self._on_table_clicked)

        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)

        if self._rich:
            header.resizeSection(0, 44)
            header.setMinimumHeight(34)
            header.setIconSize(QSize(9, 9))
            header.setDefaultAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            table.setFrameShape(QFrame.Shape.NoFrame)
            table.setWordWrap(False)
            table.setIconSize(QSize(20, 20))
            table.verticalHeader().setDefaultSectionSize(40)
            header.sectionResized.connect(self._on_section_resized)
        else:
            header.resizeSection(0, 46)
            header.setMinimumHeight(30)
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
            table.setIconSize(QSize(16, 16))
            table.verticalHeader().setDefaultSectionSize(36)

        return table

    # ------------------------------------------------------------------
    # Public list API
    # ------------------------------------------------------------------

    def set_entries(
        self, entries: list[MoveListEntry], *, max_seconds: float = 30.0
    ) -> None:
        self.entries = list(entries)
        self._max_seconds = max_seconds
        if self.current_index >= len(self.entries):
            self.current_index = len(self.entries) - 1
        self._render()

    def append_entry(self, entry: MoveListEntry) -> None:
        if self.current_index < len(self.entries) - 1:
            del self.entries[self.current_index + 1 :]
        self.entries.append(entry)
        self.current_index = len(self.entries) - 1
        self._render()

    def update_entry(
        self,
        index: int,
        *,
        classification: str | None = None,
        time_spent: float | None = None,
        variation_count: int | None = None,
    ) -> None:
        if not 0 <= index < len(self.entries):
            return
        changes: dict = {}
        if classification is not None:
            changes["classification"] = classification
        if time_spent is not None:
            changes["time_spent"] = time_spent
        if variation_count is not None:
            changes["variation_count"] = variation_count
        if not changes:
            return
        self.entries[index] = replace(self.entries[index], **changes)
        self._refresh_entry_cell(index)
        self._notify_state()

    def update_entries(self, updates: dict[int, dict]) -> None:
        """Apply several move-cell changes with one widget pass.

        ``updates`` maps a move index to the fields accepted by
        :meth:`update_entry`. Analysis delivers a burst of these at the end of
        a game, so this avoids repainting the table once per move.
        """
        changed: list[int] = []
        for index, changes in updates.items():
            if not 0 <= index < len(self.entries):
                continue
            entry = replace(self.entries[index], **changes)
            if entry == self.entries[index]:
                continue
            self.entries[index] = entry
            changed.append(index)

        if not changed:
            return
        for index in changed:
            self._refresh_entry_cell(index)
        self._notify_state()

    def _refresh_entry_cell(self, index: int) -> None:
        if self._rich:
            self._update_rich_cell(index)
        else:
            self._update_plain_cell(index)

    def set_classification(self, index: int, classification: str | None) -> None:
        if not 0 <= index < len(self.entries):
            return
        self.entries[index] = replace(
            self.entries[index], classification=classification
        )
        self._refresh_entry_cell(index)
        self._notify_state()

    def set_pending(self, index: int, pending: bool = True) -> None:
        self.set_classification(index, "Pending" if pending else None)

    def clear_pending(self, index: int) -> None:
        """Remove the transient pending marker without touching a real label."""
        if not 0 <= index < len(self.entries):
            return
        if self.entries[index].classification != "Pending":
            return
        self.set_classification(index, None)

    def set_variation_counts(self, counts: dict[int, int]) -> None:
        self._variation_counts = {
            int(index): int(count) for index, count in counts.items() if count > 0
        }
        for index, entry in enumerate(self.entries):
            desired = self._variation_counts.get(index, 0)
            if entry.variation_count != desired:
                self.entries[index] = replace(entry, variation_count=desired)
        for index, widget in self._live_move_widgets():
            if sip.isdeleted(widget):
                continue
            widget.set_variation_count(self._variation_counts.get(index, 0))
        if not self._rich:
            self.table.viewport().update()
        self._notify_state()

    def set_current_index(self, index: int) -> None:
        if not -1 <= index < len(self.entries):
            return
        self.current_index = index
        self._apply_selection()
        self._notify_state()

    def clear_entries(self) -> None:
        self.entries = []
        self.current_index = -1
        self._variation_counts = {}
        self._reset_table()
        self._notify_state()

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _render(self) -> None:
        if self._rich:
            self._render_rich()
        else:
            self._render_plain()
        self._apply_selection()
        self._notify_state()

    def _reset_table(self) -> None:
        if self._rich:
            self._clear_cell_widgets()
        self.table.clearContents()
        self.table.setRowCount(0)
        self._painted_index = -1

    def _render_plain(self) -> None:
        self._reset_table()
        self.table.setRowCount((len(self.entries) + 1) // 2)

        for index, entry in enumerate(self.entries):
            row, column = self._row_column(index)
            if column == 1:
                number = QTableWidgetItem(str(row + 1))
                number.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                number.setFlags(Qt.ItemFlag.ItemIsEnabled)
                number.setForeground(
                    QBrush(QColor(Styles.COLOR_TEXT_SECONDARY))
                )
                self.table.setItem(row, 0, number)

            item = QTableWidgetItem(self._plain_text(entry))
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            item.setData(Qt.ItemDataRole.UserRole, index)
            self._style_plain_item(item, entry)
            self.table.setItem(row, column, item)

    def _render_rich(self) -> None:
        self._reset_table()
        self.table.setRowCount((len(self.entries) + 1) // 2)

        for index, entry in enumerate(self.entries):
            row, column = self._row_column(index)
            if column == 1:
                number = QTableWidgetItem(
                    str(entry.move_number if entry.move_number else row + 1)
                )
                number.setTextAlignment(
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
                )
                number.setFlags(Qt.ItemFlag.ItemIsEnabled)
                number.setForeground(
                    QBrush(QColor(Styles.COLOR_TEXT_SECONDARY))
                )
                self.table.setItem(row, 0, number)

            cell = self._make_rich_cell(entry, index)
            self.think_bars.append(cell)
            self.move_widgets[index] = cell

            item = QTableWidgetItem()
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setSizeHint(QSize(120, 38))
            self.table.setItem(row, column, item)
            self.table.setCellWidget(row, column, cell)

        QTimer.singleShot(0, self.update_compact_mode)

    def _make_rich_cell(self, entry: MoveListEntry, index: int) -> MoveCellWidget:
        cell = MoveCellWidget(parent=self.table)
        cell.set_entry(
            entry,
            index,
            icon=self._icon_for(entry),
            max_seconds=self._max_seconds,
            variation_count=entry.variation_count,
        )
        cell.clicked.connect(self._on_cell_clicked)
        cell.variation_clicked.connect(self.variation_requested.emit)
        return cell

    def _update_rich_cell(self, index: int) -> None:
        widget = self.move_widgets.get(index)
        if widget is None or sip.isdeleted(widget):
            self.move_widgets.pop(index, None)
            return
        entry = self.entries[index]
        widget.set_entry(
            entry,
            index,
            icon=self._icon_for(entry),
            max_seconds=self._max_seconds,
            variation_count=entry.variation_count,
        )

    def _update_plain_cell(self, index: int) -> None:
        """Refresh one plain table item without rebuilding the whole table."""
        row, column = self._row_column(index)
        entry = self.entries[index]
        item = self.table.item(row, column)
        if item is None:
            item = QTableWidgetItem()
            item.setTextAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            self.table.setItem(row, column, item)
        item.setText(self._plain_text(entry))
        item.setData(Qt.ItemDataRole.UserRole, index)
        item.setFont(self.table.font())
        item.setIcon(QIcon())
        self._style_plain_item(item, entry)

    @staticmethod
    def _plain_text(entry: MoveListEntry) -> str:
        if entry.classification == "Pending":
            return f"~ {entry.san} ~"
        return entry.san

    def _style_plain_item(self, item: QTableWidgetItem, entry: MoveListEntry) -> None:
        classification = entry.classification
        if classification == "Pending":
            item.setForeground(QBrush(QColor(Styles.COLOR_TEXT_MUTED)))
            return
        if classification:
            icon = self.resource_manager.get_icon(classification)
            if not icon.isNull():
                item.setIcon(icon)
            color_hex = Styles.get_class_color(classification)
            if color_hex:
                item.setForeground(QBrush(QColor(color_hex)))
            if classification in {"Brilliant", "Blunder", "Mistake", "Miss"}:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            return
        item.setForeground(QBrush(QColor(Styles.COLOR_TEXT_PRIMARY)))

    def _icon_for(self, entry: MoveListEntry) -> QIcon | None:
        if not entry.classification or entry.classification == "Pending":
            return None
        return self.resource_manager.get_icon(entry.classification)

    # ------------------------------------------------------------------
    # Selection / navigation state
    # ------------------------------------------------------------------

    def _apply_selection(self) -> None:
        previous_index = self._painted_index
        current_index = self.current_index

        self.table.clearSelection()
        if current_index >= 0:
            row, column = self._row_column(current_index)
            self.table.setCurrentCell(row, column)
            item = self.table.item(row, column)
            if item is not None:
                self.table.scrollToItem(item)

        if self._rich:
            active_row = current_index // 2 if current_index >= 0 else None
            for index in self._affected_row_indices(previous_index, current_index):
                widget = self.move_widgets.get(index)
                if widget is None or sip.isdeleted(widget):
                    continue
                widget.set_state(
                    selected=index == current_index,
                    row_active=index // 2 == active_row,
                )
        self._painted_index = current_index

    @staticmethod
    def _affected_row_indices(previous_index: int, current_index: int) -> set[int]:
        """Cells whose selection tint can change between two positions."""
        affected: set[int] = set()
        for index in (previous_index, current_index):
            if index < 0:
                continue
            row = index // 2
            affected.update((row * 2, row * 2 + 1))
        return affected

    def _notify_state(self) -> None:
        self.state_changed.emit(self.current_index, len(self.entries))

    @staticmethod
    def _row_column(index: int) -> tuple[int, int]:
        return index // 2, (index % 2) + 1

    # ------------------------------------------------------------------
    # Clicks and keyboard forwarding
    # ------------------------------------------------------------------

    def _on_cell_clicked(self, index: int) -> None:
        if 0 <= index < len(self.entries):
            self.move_selected.emit(index)

    def _on_table_clicked(self, row: int, column: int) -> None:
        if column == 0:
            index = row * 2
        else:
            item = self.table.item(row, column)
            index = item.data(Qt.ItemDataRole.UserRole) if item else None
        if index is None or not 0 <= index < len(self.entries):
            return
        if not self._rich and index == self.current_index:
            return
        self.move_selected.emit(index)

    def _plain_branch_hit(self, pos: QPoint) -> int | None:
        """Return move index when ``pos`` lies inside a plain cell's branch glyph."""
        item = self.table.itemAt(pos)
        if item is None or item.column() not in (1, 2):
            return None
        move_idx = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(move_idx, int) or self._variation_counts.get(move_idx, 0) <= 0:
            return None
        if _PlainBranchDelegate.icon_rect(self.table.visualItemRect(item)).contains(pos):
            return move_idx
        return None

    def eventFilter(self, source, event):
        if source is self.table.viewport() and not self._rich:
            etype = event.type()
            if etype == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                if self._plain_branch_hit(event.position().toPoint()) is not None:
                    return True
            elif etype == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                hit = self._plain_branch_hit(event.position().toPoint())
                if hit is not None:
                    self.variation_requested.emit(hit)
                    return True
            elif etype == QEvent.Type.MouseMove:
                hit = self._plain_branch_hit(event.position().toPoint())
                viewport = self.table.viewport()
                if hit is not None:
                    count = self._variation_counts.get(hit, 0)
                    viewport.setCursor(Qt.CursorShape.PointingHandCursor)
                    viewport.setToolTip(
                        trn("moves.cell.explore_variations_tooltip", count, count=count)
                    )
                else:
                    viewport.setCursor(Qt.CursorShape.ArrowCursor)
                    if viewport.toolTip():
                        viewport.setToolTip("")

        nav_keys = {
            Qt.Key.Key_Left,
            Qt.Key.Key_Right,
            Qt.Key.Key_Up,
            Qt.Key.Key_Down,
            Qt.Key.Key_Home,
            Qt.Key.Key_End,
        }
        if (
            source is self.table
            and event.type() == QEvent.Type.KeyPress
            and event.key() in nav_keys
        ):
            parent = self.parent()
            while parent is not None:
                from PyQt6.QtWidgets import QMainWindow

                if isinstance(parent, QMainWindow):
                    parent.keyPressEvent(event)
                    return True
                parent = parent.parent()
        return super().eventFilter(source, event)

    # ------------------------------------------------------------------
    # Compact mode / cell-widget lifecycle
    # ------------------------------------------------------------------

    def update_compact_mode(self) -> None:
        if not self._rich:
            return
        widgets = self._live_move_widgets()
        if not widgets:
            return
        compact = self.table.columnWidth(1) < 100
        for _index, widget in widgets:
            widget.set_compact(compact)

    def _on_section_resized(self, *_args) -> None:
        self.update_compact_mode()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_compact_mode()

    def showEvent(self, event):
        super().showEvent(event)
        if self._rich:
            QTimer.singleShot(0, self.update_compact_mode)

    def _clear_cell_widgets(self) -> None:
        for widget in self.think_bars:
            if sip.isdeleted(widget):
                continue
            widget.setParent(None)
            widget.deleteLater()
        self.think_bars.clear()
        self.move_widgets.clear()

    def _live_move_widgets(self) -> list[tuple[int, MoveCellWidget]]:
        live: list[tuple[int, MoveCellWidget]] = []
        for index, widget in list(self.move_widgets.items()):
            if sip.isdeleted(widget):
                self.move_widgets.pop(index, None)
                continue
            live.append((index, widget))
        return live

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------

    def refresh_styles(self) -> None:
        if self._rich:
            self._setup_header()
            secondary = QColor(Styles.COLOR_TEXT_SECONDARY)
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item:
                    item.setForeground(QBrush(secondary))
            for _index, cell in self._live_move_widgets():
                cell.refresh_styles()
            self._apply_selection()
            return

        self._render_plain()
        self._apply_selection()

    def _setup_header(self) -> None:
        header = self.table.horizontalHeader()
        header.setIconSize(QSize(9, 9))
        white_item = self.table.horizontalHeaderItem(1)
        black_item = self.table.horizontalHeaderItem(2)
        if white_item is not None:
            white_item.setIcon(self._header_dot(Styles.COLOR_PIECE_WHITE))
        if black_item is not None:
            black_item.setIcon(self._header_dot(Styles.COLOR_PIECE_BLACK))

    @staticmethod
    def _header_dot(color: str) -> QIcon:
        size = 10
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(Styles.COLOR_BORDER_LIGHT), 1))
        painter.setBrush(QColor(color))
        painter.drawEllipse(1, 1, size - 2, size - 2)
        painter.end()
        return QIcon(pixmap)
