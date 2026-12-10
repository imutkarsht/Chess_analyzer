"""Shared building blocks for the Time & Clock Analytics card."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from src.gui.components import Card, CardSize, CardVariant, IconLabel, Label, TextRole, TextTone
from src.gui.styles import Styles


class IconTile(Card):
    """Small rounded tile holding a single monochrome icon."""

    def __init__(
        self,
        icon_name: str,
        *,
        size: int = 32,
        icon_size: int = 16,
        color: str = Styles.COLOR_TEXT_SECONDARY,
        radius: int = 6,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            variant=CardVariant.DEFAULT,
            size=CardSize.COMPACT,
            width=size,
            height=size,
            padding=0,
            spacing=0,
            radius=radius,
            object_name="IconTile",
            parent=parent,
        )
        self.body_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body_layout.addWidget(IconLabel(icon_name, size=icon_size, color=color))


class StatPanel(Card):
    """Panel with an optional icon/threshold, a hero value and a description."""

    def __init__(
        self,
        *,
        object_name: str,
        title: str,
        value: str,
        description: str,
        icon_name: str | None = None,
        icon_color: str = Styles.COLOR_TEXT_SECONDARY,
        threshold: str | None = None,
        title_tone: TextTone = TextTone.PRIMARY,
        title_size: int = 12,
        title_weight: int = 700,
        value_tone: TextTone = TextTone.PRIMARY,
        value_size: int = 24,
        description_tone: TextTone = TextTone.SECONDARY,
        variant: CardVariant = CardVariant.SUBTLE,
        border_color: str | None = None,
        radius: int = 8,
        padding: tuple[int, int] | tuple[int, int, int, int] = (14, 12),
        spacing: int = 4,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(
            variant=variant,
            size=CardSize.SM,
            padding=padding,
            spacing=spacing,
            radius=radius,
            border_color=border_color,
            object_name=object_name,
            parent=parent,
        )
        layout = self.body_layout
        layout.setSpacing(spacing)

        if icon_name is not None or threshold is not None:
            top = QHBoxLayout()
            top.setContentsMargins(0, 0, 0, 0)
            top.setSpacing(6)
            if icon_name is not None:
                top.addWidget(IconLabel(icon_name, size=14, color=icon_color))
            top.addWidget(self._title_label(title, title_tone, title_size, title_weight))
            top.addStretch()
            if threshold is not None:
                top.addWidget(Label(threshold, role=TextRole.MICRO, size=9, tone=TextTone.MUTED))
            layout.addLayout(top)
        else:
            layout.addWidget(self._title_label(title, title_tone, title_size, title_weight))

        layout.addWidget(
            Label(value, role=TextRole.BODY, tone=value_tone, size=value_size, weight=800)
        )
        layout.addWidget(Label(description, role=TextRole.MICRO, size=10, tone=description_tone))

    @staticmethod
    def _title_label(
        text: str,
        tone: TextTone,
        size: int,
        weight: int,
    ) -> Label:
        return Label(
            text,
            role=TextRole.BODY,
            tone=tone,
            size=size,
            weight=weight,
        )


class NoClockBanner(QFrame):
    """Explains why a clock-dependent view has no data."""

    def __init__(self, note: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setStyleSheet(
            f"""
            QFrame {{
                background-color: {Styles.COLOR_SURFACE_LIGHT};
                border: 1px dashed {Styles.COLOR_BORDER};
                border-radius: 8px;
                padding: 24px;
            }}
            """
        )
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.setSpacing(8)

        title = Label(
            "No Clock Timestamps Recorded",
            role=TextRole.BODY_LARGE,
            weight=700,
        )
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        desc = Label(
            f"{note}\nGames imported from Chess.com or Lichess automatically include clock comments.\n"
            "View the 'Formats' tab for win rates and accuracy by time control.",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(desc)
