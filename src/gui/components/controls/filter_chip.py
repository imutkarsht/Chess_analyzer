"""Removable filter token with separate open and remove actions."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QWidget

from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.theme import ThemeManager
from src.i18n import tr


def _dot_icon(color: str) -> QIcon:
    pixmap = QPixmap(8, 8)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawEllipse(1, 1, 6, 6)
    painter.end()
    return QIcon(pixmap)


class FilterChip(QFrame):
    """A compact token whose body opens a filter and whose × removes it."""

    open_requested = pyqtSignal()
    remove_requested = pyqtSignal()

    def __init__(
        self,
        text: str,
        *,
        dot_color: str,
        accessible_label: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("FilterChip")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        ThemeManager.instance().theme_changed.connect(self._on_theme_changed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 2, 1)
        layout.setSpacing(0)

        self.body = Button(
            text,
            ButtonVariant.GHOST,
            ButtonSize.SM,
            icon=_dot_icon(dot_color),
            icon_position="left",
            icon_size=8,
            font_weight=600,
            on_click=lambda: self.open_requested.emit(),
            parent=self,
        )
        self.body.setAccessibleName(
            tr("controls.filter_chip.open_a11y", label=accessible_label)
            if accessible_label
            else text
        )
        self.body.setToolTip(tr("controls.filter_chip.change_tooltip"))
        layout.addWidget(self.body)

        self.close_button = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.SM,
            icon="times",
            icon_position="only",
            tooltip=tr("controls.filter_chip.remove_tooltip"),
            on_click=lambda: self.remove_requested.emit(),
            parent=self,
        )
        self.close_button.setAccessibleName(
            tr("controls.filter_chip.remove_a11y", label=accessible_label)
            if accessible_label
            else tr("controls.filter_chip.remove_tooltip")
        )
        layout.addWidget(self.close_button)
        self._sync_height()

    def _sync_height(self) -> None:
        floor = ThemeManager.scaled_px(30)
        body_hint = max(self.body.minimumHeight(), self.body.sizeHint().height())
        self.setMinimumHeight(max(floor, body_hint + 2))

    def _on_theme_changed(self, *_args) -> None:
        try:
            self._sync_height()
        except RuntimeError:
            pass
        self.refresh_styles()

    def refresh_styles(self) -> None:
        """Chip chrome is global; the body and close buttons self-refresh."""
        self.style().unpolish(self)
        self.style().polish(self)
