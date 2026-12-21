"""Header for the import workspace."""

from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Label,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.i18n import tr, trn


class ImportHeader(QFrame):
    """Back navigation, source summary, and batch counters."""

    back_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("ImportHeader")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 14)
        layout.setSpacing(12)

        self.btn_back = Button(
            tr("import.header.back_to_history"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            icon="arrow-left",
            on_click=self.back_requested.emit,
        )
        layout.addWidget(self.btn_back)

        title_box = QVBoxLayout()
        title_box.setSpacing(2)
        self.lbl_title = Label(
            tr("import.header.title"), role=TextRole.DIALOG_TITLE, weight=700
        )
        self.lbl_subtitle = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY
        )
        title_box.addWidget(self.lbl_title)
        title_box.addWidget(self.lbl_subtitle)
        layout.addLayout(title_box, 1)

        self.badge_count = StatusBadge(
            trn("import.header.game_count", 0, count=0),
            TextTone.ACCENT,
            variant="tonal",
            font_size=13,
            weight=700,
            padding="7px 14px",
            radius=12,
        )
        self.badge_saved = StatusBadge(
            tr("import.header.in_history", count=0),
            TextTone.SECONDARY,
            variant="tonal",
            font_size=13,
            weight=600,
            padding="7px 14px",
            radius=12,
        )
        layout.addWidget(self.badge_count)
        layout.addWidget(self.badge_saved)
        self.refresh_styles()

    def set_batch_info(self, label: str, count: int, saved: int) -> None:
        self.lbl_subtitle.setText(label)
        self.badge_count.setText(trn("import.header.game_count", count, count=count))
        self.badge_saved.setText(tr("import.header.in_history", count=saved))

    def reset(self) -> None:
        self.lbl_subtitle.setText("")
        self.badge_count.setText(trn("import.header.game_count", 0, count=0))
        self.badge_saved.setText(tr("import.header.in_history", count=0))

    def refresh_styles(self) -> None:
        """Header chrome is global; buttons self-refresh."""
        self.style().unpolish(self)
        self.style().polish(self)
