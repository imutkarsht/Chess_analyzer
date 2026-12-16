"""Shadcn-style delegates for the import table."""

from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import (
    QHeaderView,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
)

from src.backend.models.import_candidates import GameCandidate
from src.gui.board import MiniBoardConfig, render_mini_board_pixmap
from src.gui.import_workspace.model import ROLE_ROW_CHECKED
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.theme.typography import TextTone
from src.i18n import tr


def _visible_row_edges(option: QStyleOptionViewItem, column: int) -> tuple[bool, bool]:
    table = option.widget
    if table is None or not hasattr(table, "horizontalHeader"):
        return True, True
    header = table.horizontalHeader()
    visual = header.visualIndex(column)
    if visual < 0:
        return True, True
    count = header.count()
    is_first = not any(
        not header.isSectionHidden(header.logicalIndex(idx))
        for idx in range(visual)
    )
    is_last = not any(
        not header.isSectionHidden(header.logicalIndex(idx))
        for idx in range(visual + 1, count)
    )
    return is_first, is_last


class ImportRowDelegate(QStyledItemDelegate):
    """Paints compact card-like rows with History-style selection chrome."""

    def _paint_row_surface(
        self, painter: QPainter, option: QStyleOptionViewItem, index
    ) -> None:
        checked = bool(index.data(ROLE_ROW_CHECKED))
        hovered_row = (
            option.widget.property("hoveredRow")
            if option.widget is not None
            else -1
        )
        hovered = hovered_row == index.row()
        is_first, is_last = _visible_row_edges(option, index.column())

        row_rect = QRectF(option.rect).adjusted(
            4.0 if is_first else -8.0,
            2.0,
            -4.0 if is_last else 8.0,
            -2.0,
        )
        if checked:
            fill = QColor(
                Styles.blend_hex(
                    Styles.COLOR_SURFACE,
                    Styles.COLOR_ACCENT,
                    0.11 if hovered else 0.08,
                )
            )
            border = QColor(Styles.COLOR_ACCENT)
            border_width = 1.2
        elif hovered:
            fill = QColor(Styles.COLOR_SURFACE_LIGHT)
            border = QColor(Styles.COLOR_TEXT_MUTED)
            border_width = 1.0
        else:
            fill = QColor(Styles.COLOR_SURFACE)
            border = QColor(Styles.COLOR_BORDER)
            border_width = 1.0

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setClipRect(option.rect)
        painter.setPen(QPen(border, border_width))
        painter.setBrush(fill)
        painter.drawRoundedRect(row_rect.adjusted(0.6, 0.6, -0.6, -0.6), 6.0, 6.0)
        painter.restore()

    def paint(self, painter, option, index):
        self._paint_row_surface(painter, option, index)
        opt = QStyleOptionViewItem(option)
        opt.state &= ~(
            QStyle.StateFlag.State_Selected
            | QStyle.StateFlag.State_HasFocus
            | QStyle.StateFlag.State_MouseOver
        )
        opt.palette.setColor(
            QPalette.ColorRole.HighlightedText,
            QColor(Styles.COLOR_TEXT_PRIMARY),
        )
        super().paint(painter, opt, index)


def _paint_checkbox(
    painter: QPainter, center, checked: bool, partial: bool = False
) -> None:
    size = 16
    box = QRectF(
        center.x() - size / 2,
        center.y() - size / 2,
        size,
        size,
    )
    fill = QColor(
        Styles.COLOR_ACCENT
        if checked or partial
        else Styles.COLOR_SURFACE
    )
    border = QColor(
        Styles.COLOR_ACCENT
        if checked or partial
        else Styles.COLOR_TEXT_MUTED
    )
    painter.setPen(QPen(border, 1.2))
    painter.setBrush(fill)
    painter.drawRoundedRect(box, 4, 4)
    if checked:
        painter.setPen(
            QPen(
                QColor(Styles.COLOR_ON_ACCENT),
                1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin,
            )
        )
        painter.drawLine(
            int(box.left() + 4),
            int(box.center().y()),
            int(box.center().x() - 1),
            int(box.bottom() - 4),
        )
        painter.drawLine(
            int(box.center().x() - 1),
            int(box.bottom() - 4),
            int(box.right() - 4),
            int(box.top() + 4),
        )
    elif partial:
        painter.setPen(
            QPen(
                QColor(Styles.COLOR_ON_ACCENT),
                1.8,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
            )
        )
        painter.drawLine(
            int(box.left() + 4),
            int(box.center().y()),
            int(box.right() - 4),
            int(box.center().y()),
        )


class CheckboxDelegate(ImportRowDelegate):
    """Paints a compact rounded checkbox and toggles it on click."""

    def paint(self, painter, option, index):
        self._paint_row_surface(painter, option, index)
        candidate: GameCandidate | None = index.data(
            Qt.ItemDataRole.UserRole
        )
        if candidate is not None and candidate.in_history:
            return
        checked = (
            index.data(Qt.ItemDataRole.CheckStateRole)
            == Qt.CheckState.Checked
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paint_checkbox(painter, option.rect.center(), checked)
        painter.restore()

    def editorEvent(self, event, model, option, index):  # noqa: N802 - Qt override
        candidate: GameCandidate | None = index.data(
            Qt.ItemDataRole.UserRole
        )
        if candidate is None or candidate.in_history:
            return False
        if event.type() != QEvent.Type.MouseButtonRelease:
            return False
        if not option.rect.contains(event.position().toPoint()):
            return False
        checked = (
            index.data(Qt.ItemDataRole.CheckStateRole)
            == Qt.CheckState.Checked
        )
        model.setData(
            index,
            Qt.CheckState.Unchecked if checked else Qt.CheckState.Checked,
            Qt.ItemDataRole.CheckStateRole,
        )
        return True


class CheckboxHeader(QHeaderView):
    """Header with a select-all checkbox over the first column."""

    toggled = pyqtSignal(bool)

    def __init__(self, orientation, parent=None):
        super().__init__(orientation, parent)
        self._checked = False
        self._partial = False
        self.setSectionsClickable(True)

    def set_state(self, checked: bool, partial: bool = False) -> None:
        if checked == self._checked and partial == self._partial:
            return
        self._checked = checked
        self._partial = partial
        self.viewport().update()

    def paintSection(self, painter, rect, logicalIndex):  # noqa: N802 - Qt override
        super().paintSection(painter, rect, logicalIndex)
        if logicalIndex != 0:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _paint_checkbox(
            painter, rect.center(), self._checked, self._partial
        )
        painter.restore()

    def mousePressEvent(self, event):  # noqa: N802 - Qt override
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.logicalIndexAt(event.position().toPoint()) == 0
        ):
            self.toggled.emit(not self._checked)
            return
        super().mousePressEvent(event)


class StatusPillDelegate(ImportRowDelegate):
    """Paints Saved/New as a compact semantic pill."""

    def paint(self, painter, option, index):
        self._paint_row_surface(painter, option, index)
        candidate: GameCandidate | None = index.data(
            Qt.ItemDataRole.UserRole
        )
        if candidate is None:
            return
        text = (
            tr("import.status.saved")
            if candidate.in_history
            else tr("import.status.new")
        )
        tone = TextTone.GOOD if candidate.in_history else TextTone.MUTED
        color = QColor(Styles.get_tone_color(tone))
        background = QColor(color)
        background.setAlpha(28 if candidate.in_history else 20)

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont(option.font)
        font.setPixelSize(ThemeManager.scaled_px(11))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 18
        height = ThemeManager.scaled_px(22)
        rect = QRectF(
            option.rect.center().x() - width / 2,
            option.rect.center().y() - height / 2,
            width,
            height,
        )
        painter.setPen(QPen(color, 1))
        painter.setBrush(background)
        painter.drawRoundedRect(rect, 11, 11)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class BoardDelegate(ImportRowDelegate):
    """Paints a cached board thumb; never creates one widget per row."""

    def __init__(self, parent=None, size: int = 72):
        super().__init__(parent)
        self._size = size

    def paint(self, painter, option, index):
        self._paint_row_surface(painter, option, index)
        candidate: GameCandidate | None = index.data(
            Qt.ItemDataRole.UserRole
        )
        if candidate is None:
            return
        side = self._size
        rect = QRectF(
            option.rect.center().x() - side / 2,
            option.rect.center().y() - side / 2,
            side,
            side,
        )
        pixmap = None
        if candidate.last_fen:
            pixmap = self._render(
                candidate.last_fen,
                candidate.last_move_uci,
                candidate.is_chess960,
                dpr=max(1.0, float(painter.device().devicePixelRatioF())),
            )

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if pixmap is not None:
            painter.drawPixmap(rect.toRect(), pixmap)
        else:
            painter.setBrush(QColor(Styles.COLOR_SURFACE_LIGHT))
            painter.setPen(QPen(QColor(Styles.COLOR_BORDER), 1))
            painter.drawRoundedRect(rect, 5, 5)
            font = QFont(option.font)
            font.setPixelSize(ThemeManager.scaled_px(18))
            painter.setFont(font)
            painter.setPen(QColor(Styles.COLOR_TEXT_MUTED))
            painter.drawText(
                rect, Qt.AlignmentFlag.AlignCenter, "♟"
            )
            painter.restore()
            return
        painter.setPen(QPen(QColor(Styles.COLOR_BORDER), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(rect, 5, 5)
        painter.restore()

    def _render(
        self,
        fen: str,
        last_move_uci: str | None = None,
        chess960: bool = False,
        *,
        dpr: float = 1.0,
    ) -> QPixmap | None:
        pixmap = render_mini_board_pixmap(
            fen,
            MiniBoardConfig(
                size=self._size,
                chess960=chess960,
                last_move_uci=last_move_uci,
            ),
            dpr=dpr,
        )
        return None if pixmap.isNull() else pixmap
