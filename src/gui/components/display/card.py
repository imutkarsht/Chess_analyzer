# SPDX-License-Identifier: GPL-3.0-only
"""Central shadcn-inspired Card primitive and card selection group."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from enum import StrEnum
from typing import Any

from PyQt6 import sip
from PyQt6.QtCore import QMimeData, QObject, QPoint, QRect, QRectF, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QDrag, QIcon, QKeyEvent, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QBoxLayout,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.components.controls.checkbox import Checkbox, CheckboxVariant
from src.gui.components.display.icon_label import IconLabel
from src.gui.components.display.label import Label
from src.gui.components.feedback.empty_state import EmptyState
from src.gui.icons import IconSpec
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets, ThemeManager
from src.gui.theme.typography import TextRole, TextTone
from src.i18n import tr

CARD_DRAG_MIME = "application/x-card-item"
_DEFAULT_ID_PREFIX = "card"
_INTERACTIVE_CHILDREN = (
    QAbstractButton,
    QAbstractSpinBox,
    QComboBox,
    QLineEdit,
    QTextEdit,
)


class CardVariant(StrEnum):
    """Surface styles aligned with shadcn/ui card treatments."""

    DEFAULT = "default"
    ELEVATED = "elevated"
    SUBTLE = "subtle"
    OUTLINE = "outline"
    GHOST = "ghost"


class CardSize(StrEnum):
    """Density presets controlling corner radius, padding, and spacing."""

    COMPACT = "compact"
    SM = "sm"
    MD = "md"
    LG = "lg"


class CardSelectionIndicator(StrEnum):
    """Visual selection cues when ``selectable=True``."""

    RING = "ring"
    CHECKBOX = "checkbox"
    CHECK_BADGE = "check_badge"
    NONE = "none"


_SIZE_SPECS: dict[CardSize, dict[str, int]] = {
    CardSize.COMPACT: {"radius": 8, "pad_h": 12, "pad_v": 8, "spacing": 6},
    CardSize.SM: {"radius": 10, "pad_h": 16, "pad_v": 12, "spacing": 8},
    CardSize.MD: {"radius": 12, "pad_h": 20, "pad_v": 16, "spacing": 12},
    CardSize.LG: {"radius": 14, "pad_h": 24, "pad_v": 20, "spacing": 16},
}


def _coerce_padding(
    padding: int | tuple[int, int] | tuple[int, int, int, int] | None,
    fallback: dict[str, int],
) -> tuple[int, int, int, int]:
    if padding is None:
        return (fallback["pad_h"], fallback["pad_v"], fallback["pad_h"], fallback["pad_v"])
    if isinstance(padding, int):
        return (padding, padding, padding, padding)
    if len(padding) == 2:
        h, v = int(padding[0]), int(padding[1])
        return (h, v, h, v)
    if len(padding) == 4:
        return tuple(int(v) for v in padding)
    raise ValueError("padding must be an int, 2-tuple, or 4-tuple")


def _alpha_color(hex_color: str, alpha_f: float) -> QColor:
    color = QColor(hex_color)
    color.setAlphaF(max(0.0, min(1.0, alpha_f)))
    return color


def _mix_colors(start: QColor, end: QColor, ratio: float) -> QColor:
    t = max(0.0, min(1.0, float(ratio)))
    if start.alpha() == 0 and end.alpha() == 0:
        return QColor(0, 0, 0, 0)
    src_hex = end.name() if start.alpha() == 0 else start.name()
    dst_hex = start.name() if end.alpha() == 0 else end.name()
    out = QColor(Styles.blend_hex(src_hex, dst_hex, t))
    out.setAlphaF(start.alphaF() + (end.alphaF() - start.alphaF()) * t)
    return out


class Card(QFrame):
    """Single central shadcn-style Card container for the application."""

    clicked = pyqtSignal()
    double_clicked = pyqtSignal()
    toggled = pyqtSignal(bool)
    selection_changed = pyqtSignal(bool)
    context_menu_requested = pyqtSignal(QPoint)
    drag_started = pyqtSignal(str)
    drag_finished = pyqtSignal(str)

    def __init__(
        self,
        *,
        card_id: str | None = None,
        variant: CardVariant | str = CardVariant.DEFAULT,
        size: CardSize | str = CardSize.MD,
        orientation: Qt.Orientation | str = "vertical",
        title: str | None = None,
        subtitle: str | None = None,
        icon: QIcon | str | IconSpec | None = None,
        badge: QWidget | str | None = None,
        clickable: bool = False,
        selectable: bool = False,
        hoverable: bool | None = None,
        selected: bool = False,
        selection_indicator: CardSelectionIndicator | str = CardSelectionIndicator.RING,
        draggable: bool = False,
        show_drag_handle: bool = True,
        drag_anywhere: bool = False,
        drag_payload: Any = None,
        active: bool = False,
        accent_stripe: bool = False,
        elevation: int = 0,
        width: int | None = None,
        height: int | None = None,
        min_width: int | None = None,
        max_width: int | None = None,
        min_height: int | None = None,
        max_height: int | None = None,
        padding: int | tuple[int, int] | tuple[int, int, int, int] | None = None,
        spacing: int | None = None,
        radius: int | None = None,
        border_color: str | None = None,
        selection_color: str | None = None,
        tooltip: str | None = None,
        accessible_name: str | None = None,
        object_name: str | None = None,
        subscribe_theme: bool = True,
        on_click: Callable[[], None] | None = None,
        on_select: Callable[[bool], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._card_id = card_id or f"{_DEFAULT_ID_PREFIX}-{id(self)}"
        self._variant = CardVariant(variant)
        self._size = CardSize(size)
        self._clickable = bool(clickable or on_click is not None)
        self._selectable = bool(selectable)
        self._hoverable_override = None if hoverable is None else bool(hoverable)
        self._selected = bool(selected)
        self._selection_indicator = CardSelectionIndicator(selection_indicator)
        self._draggable = bool(draggable)
        self._show_drag_handle = bool(show_drag_handle)
        self._drag_anywhere = bool(drag_anywhere)
        self._drag_payload = drag_payload
        self._active = bool(active)
        self._accent_stripe = bool(accent_stripe)
        self._elevation = max(0, int(elevation))
        self._owns_elevation = False
        self._padding_override = padding
        self._spacing_override = spacing
        self._radius_override = radius
        self._border_color = border_color
        self._selection_color = selection_color
        self._hovered = False
        self._pressed = False
        self._hover_progress = 0.0
        self._drag_start_pos: QPoint | None = None
        self._drag_in_flight = False

        self._header_widget: QWidget | None = None
        self._header_title: Label | None = None
        self._header_actions_layout: QHBoxLayout | None = None
        self._selection_checkbox: Checkbox | None = None
        self._selection_badge: IconLabel | None = None
        self._drag_handle: IconLabel | None = None
        self._content_widget: QWidget | None = None
        self._footer_widget: QWidget | None = None
        self._footer_layout: QHBoxLayout | None = None

        self.setObjectName(object_name or "Card")
        self.setProperty("card", "true")
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        if tooltip:
            self.setToolTip(tooltip)
        if accessible_name:
            self.setAccessibleName(accessible_name)

        self._root_layout = QVBoxLayout(self)
        horizontal = (
            orientation == Qt.Orientation.Horizontal
            or (isinstance(orientation, str) and orientation.lower() == "horizontal")
        )
        self._body_layout: QBoxLayout = QHBoxLayout() if horizontal else QVBoxLayout()
        self._body_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.addLayout(self._body_layout, stretch=1)

        self.set_dimensions(
            width=width,
            height=height,
            min_width=min_width,
            max_width=max_width,
            min_height=min_height,
            max_height=max_height,
        )
        self._apply_density()
        self.setProperty("cardVariant", self._variant.value)
        self.setProperty("cardSize", self._size.value)
        if self._selected or self._active or self._accent_stripe:
            self._sync_properties()
        self._apply_interaction_chrome()
        self._apply_elevation()

        if any(v is not None for v in (title, subtitle, icon, badge)):
            self.set_header(title=title, subtitle=subtitle, icon=icon, badge=badge)
        else:
            self._sync_chrome()

        if on_click is not None:
            self.clicked.connect(on_click)
        if on_select is not None:
            self.toggled.connect(on_select)

        if subscribe_theme:
            tm = ThemeManager.instance()
            tm.theme_changed.connect(self._on_theme_changed)
            tm.accent_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------
    # Properties & Configuration Setters
    # ------------------------------------------------------------------
    @property
    def card_id(self) -> str:
        return self._card_id

    @card_id.setter
    def card_id(self, value: str) -> None:
        self._card_id = value

    @property
    def variant(self) -> CardVariant:
        return self._variant

    @property
    def size_preset(self) -> CardSize:
        return self._size

    @property
    def body_layout(self) -> QBoxLayout:
        return self._body_layout

    @property
    def content_widget(self) -> QWidget | None:
        return self._content_widget

    @property
    def drag_payload(self) -> Any:
        return self._drag_id_or_payload()

    @drag_payload.setter
    def drag_payload(self, value: Any) -> None:
        self._drag_payload = value

    def _drag_id_or_payload(self) -> Any:
        return self._card_id if self._drag_payload is None else self._drag_payload

    @pyqtProperty(float)
    def hoverProgress(self) -> float:  # noqa: N802 - Qt property name
        return self._hover_progress

    @hoverProgress.setter
    def hoverProgress(self, value: float) -> None:  # noqa: N802 - Qt property name
        clamped = max(0.0, min(1.0, float(value)))
        if abs(clamped - self._hover_progress) > 1e-4:
            self._hover_progress = clamped
            self.update()

    def resolved_radius(self) -> int:
        return (
            _SIZE_SPECS[self._size]["radius"]
            if self._radius_override is None
            else int(self._radius_override)
        )

    def set_variant(self, variant: CardVariant | str) -> None:
        self._variant = CardVariant(variant)
        self._sync_properties()
        self.update()

    def set_size(
        self,
        size: CardSize | str,
        *,
        padding: int | tuple[int, int] | tuple[int, int, int, int] | None = None,
        spacing: int | None = None,
        radius: int | None = None,
    ) -> None:
        self._size = CardSize(size)
        if padding is not None:
            self._padding_override = padding
        if spacing is not None:
            self._spacing_override = spacing
        if radius is not None:
            self._radius_override = radius
        self._apply_density()
        self._sync_properties()
        self.update()

    def set_dimensions(
        self,
        *,
        width: int | None = None,
        height: int | None = None,
        min_width: int | None = None,
        max_width: int | None = None,
        min_height: int | None = None,
        max_height: int | None = None,
    ) -> None:
        if width is not None:
            self.setFixedWidth(width)
        if height is not None:
            self.setFixedHeight(height)
        if min_width is not None:
            self.setMinimumWidth(min_width)
        if max_width is not None:
            self.setMaximumWidth(max_width)
        if min_height is not None:
            self.setMinimumHeight(min_height)
        if max_height is not None:
            self.setMaximumHeight(max_height)

    def set_clickable(self, clickable: bool) -> None:
        self._clickable = bool(clickable)
        self._apply_interaction_chrome()
        self.update()

    def set_selectable(
        self,
        selectable: bool,
        *,
        indicator: CardSelectionIndicator | str | None = None,
    ) -> None:
        self._selectable = bool(selectable)
        if indicator is not None:
            self._selection_indicator = CardSelectionIndicator(indicator)
        if not self._selectable and self._selected:
            self.set_selected(False, emit=False)
        self._sync_chrome()
        self._apply_interaction_chrome()
        self.update()

    def set_selection_indicator(self, indicator: CardSelectionIndicator | str) -> None:
        self._selection_indicator = CardSelectionIndicator(indicator)
        self._sync_chrome()
        self.update()

    def is_selected(self) -> bool:
        return self._selected

    def isChecked(self) -> bool:  # noqa: N802 - Button/checkable parity
        return self._selected

    def setChecked(self, checked: bool) -> None:  # noqa: N802 - Button/checkable parity
        self.set_selected(checked)

    def set_selected(self, selected: bool, *, emit: bool = True) -> None:
        next_state = bool(selected)
        changed = next_state != self._selected
        self._selected = next_state
        self._sync_properties()
        self._sync_chrome()
        if changed:
            self._on_selected_changed(next_state)
        self.update()
        if changed and emit:
            self.toggled.emit(next_state)
            self.selection_changed.emit(next_state)

    def _on_selected_changed(self, selected: bool) -> None:
        """Hook for subclasses to sync internal badges/a11y even when ``emit=False``."""
        del selected

    def set_active(self, active: bool) -> None:
        next_state = bool(active)
        if next_state != self._active:
            self._active = next_state
            self._sync_properties()
            self.update()

    def set_draggable(
        self,
        draggable: bool,
        *,
        show_handle: bool | None = None,
        drag_anywhere: bool | None = None,
    ) -> None:
        self._draggable = bool(draggable)
        if show_handle is not None:
            self._show_drag_handle = bool(show_handle)
        if drag_anywhere is not None:
            self._drag_anywhere = bool(drag_anywhere)
        self._sync_chrome()
        self._apply_interaction_chrome()
        self.update()

    def set_accent_stripe(self, enabled: bool) -> None:
        self._accent_stripe = bool(enabled)
        self._sync_properties()
        self.update()

    def set_selection_color(self, color: str | None) -> None:
        """Override the selection border/tint color (or ``None`` for theme accent)."""
        self._selection_color = color
        self.update()

    def click(self) -> None:
        """Programmatically activate the card (keyboard/test parity with buttons)."""
        self._activate()

    def set_elevation(self, elevation: int) -> None:
        self._elevation = max(0, int(elevation))
        self._apply_elevation()

    def set_hoverable(self, hoverable: bool | None) -> None:
        self._hoverable_override = None if hoverable is None else bool(hoverable)
        if not self._is_hoverable() and self._hover_progress > 0.0:
            self._hovered = False
            Motion.animate(self, b"hoverProgress", 0.0, preset=MotionPresets.STATE)
        self.update()

    def _is_hoverable(self) -> bool:
        if self._hoverable_override is not None:
            return self._hoverable_override
        return self._clickable or self._selectable

    # ------------------------------------------------------------------
    # Composable Header / Body / Footer Slots
    # ------------------------------------------------------------------
    def set_header(
        self,
        title: str | None = None,
        *,
        subtitle: str | None = None,
        icon: QIcon | str | IconSpec | None = None,
        badge: QWidget | str | None = None,
        actions: Iterable[QWidget] = (),
    ) -> QWidget:
        """Build or replace the structured shadcn header row."""
        self.clear_header()
        header = QWidget(self)
        header.setObjectName("CardHeader")
        Styles.apply_transparent(header, borderless=False)

        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        if icon is not None:
            row.addWidget(
                IconLabel(icon, size=18, tone=TextTone.ACCENT, parent=header),
                0,
                Qt.AlignmentFlag.AlignVCenter,
            )

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)
        if title is not None:
            self._header_title = Label(
                title, role=TextRole.CARD_TITLE, tone=TextTone.PRIMARY, wrap=True, parent=header
            )
            text_col.addWidget(self._header_title)
        if subtitle is not None:
            text_col.addWidget(
                Label(
                    subtitle, role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True, parent=header
                )
            )
        row.addLayout(text_col, stretch=1)

        if badge is not None:
            badge_widget = (
                Label(badge, role=TextRole.CAPTION_STRONG, tone=TextTone.ACCENT, parent=header)
                if isinstance(badge, str)
                else badge
            )
            row.addWidget(badge_widget, 0, Qt.AlignmentFlag.AlignVCenter)

        self._header_actions_layout = QHBoxLayout()
        self._header_actions_layout.setContentsMargins(0, 0, 0, 0)
        self._header_actions_layout.setSpacing(6)
        row.addLayout(self._header_actions_layout)
        for action_widget in actions:
            self._header_actions_layout.addWidget(action_widget)

        self._header_widget = header
        self._root_layout.insertWidget(0, header)
        self._sync_chrome()
        return header

    def clear_header(self) -> None:
        if self._header_widget is None:
            return
        self._root_layout.removeWidget(self._header_widget)
        self._header_widget.setParent(None)
        self._header_widget.deleteLater()
        self._header_widget = None
        self._header_title = None
        self._header_actions_layout = None
        self._selection_checkbox = None
        self._selection_badge = None
        self._drag_handle = None

    def add_header_action(self, widget: QWidget) -> None:
        """Append a button or control to the trailing header action strip."""
        if self._header_actions_layout is None:
            self.set_header(self._header_title.text() if self._header_title else "")
        assert self._header_actions_layout is not None
        self._header_actions_layout.addWidget(widget)

    def set_content(self, widget: QWidget, *, stretch: int = 1) -> None:
        """Replace the content area with a caller-owned widget."""
        if widget is self._content_widget:
            return
        self.clear_content()
        Styles.apply_transparent(widget, borderless=False)
        self._body_layout.addWidget(widget, stretch=stretch)
        self._content_widget = widget

    def new_content(self, spacing: int = 6) -> QWidget:
        """Create and install a fresh transparent vertical container widget."""
        self.clear_content()
        widget = QWidget(self)
        Styles.apply_transparent(widget, borderless=False)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(spacing)
        self._body_layout.addWidget(widget, stretch=1)
        self._content_widget = widget
        return widget

    def clear_content(self) -> None:
        if self._content_widget is not None:
            self._body_layout.removeWidget(self._content_widget)
            self._content_widget.setParent(None)
            self._content_widget.deleteLater()
            self._content_widget = None

    def show_empty(
        self,
        message: str,
        *,
        action_text: str = "",
        action: Callable[[], None] | None = None,
        stretch: int = 0,
    ) -> EmptyState:
        """Display a centered shared empty state (with optional action) inside the body."""
        container = self.new_content(spacing=10)
        empty = EmptyState(message, parent=container)
        body_layout = container.layout()
        assert body_layout is not None
        body_layout.addWidget(empty, stretch=stretch)
        if action_text:
            body_layout.addWidget(
                Button(
                    action_text,
                    ButtonVariant.OUTLINED,
                    size=ButtonSize.SM,
                    on_click=action,
                    parent=container,
                ),
                0,
                Qt.AlignmentFlag.AlignHCenter,
            )
        return empty

    def set_footer(self, widget: QWidget) -> None:
        """Install a custom footer widget at the bottom of the card."""
        self.clear_footer()
        Styles.apply_transparent(widget, borderless=False)
        self._footer_widget = widget
        self._root_layout.addWidget(widget)

    def add_footer_action(self, widget: QWidget, *, align: str = "right") -> None:
        """Append an action widget to the built-in footer strip."""
        if self._footer_layout is None:
            footer = QWidget(self)
            footer.setObjectName("CardFooter")
            Styles.apply_transparent(footer, borderless=False)
            layout = QHBoxLayout(footer)
            layout.setContentsMargins(0, 4, 0, 0)
            layout.setSpacing(8)
            if align == "right":
                layout.addStretch(1)
            self._footer_layout = layout
            self._footer_widget = footer
            self._root_layout.addWidget(footer)
        self._footer_layout.addWidget(widget)

    def clear_footer(self) -> None:
        if self._footer_widget is None:
            return
        self._root_layout.removeWidget(self._footer_widget)
        self._footer_widget.setParent(None)
        self._footer_widget.deleteLater()
        self._footer_widget = None
        self._footer_layout = None

    def refresh_styles(self) -> None:
        """Re-sync elevation/chrome tokens and trigger a clean repaint."""
        if sip.isdeleted(self):
            return
        self._apply_elevation()
        self._sync_chrome()
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    # ------------------------------------------------------------------
    # Internal Plumbing & Unified Chrome
    # ------------------------------------------------------------------
    def _on_theme_changed(self, *_args) -> None:
        if not sip.isdeleted(self):
            try:
                self.refresh_styles()
            except RuntimeError:
                pass

    def _sync_properties(self) -> None:
        self.setProperty("cardVariant", self._variant.value)
        self.setProperty("cardSize", self._size.value)
        self.setProperty("selected", self._selected)
        self.setProperty("active", self._active)
        self.setProperty("accentStripe", self._accent_stripe)

    def _apply_density(self) -> None:
        spec = _SIZE_SPECS[self._size]
        left, top, right, bottom = _coerce_padding(self._padding_override, spec)
        spacing = spec["spacing"] if self._spacing_override is None else int(self._spacing_override)
        self._root_layout.setContentsMargins(left, top, right, bottom)
        self._root_layout.setSpacing(spacing)
        self._body_layout.setSpacing(max(4, spacing // 2))

    def _apply_interaction_chrome(self) -> None:
        if self._clickable or self._selectable:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        elif self._draggable and self._drag_anywhere:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        else:
            self.unsetCursor()
            self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def _apply_elevation(self) -> None:
        if self._elevation > 0:
            self._owns_elevation = True
            ThemeManager.apply_elevation(self, elevation=self._elevation)
        elif self._owns_elevation:
            self._owns_elevation = False
            if self.graphicsEffect() is not None:
                self.setGraphicsEffect(None)

    def _ensure_header_strip(self) -> QHBoxLayout:
        if self._header_widget is not None and isinstance(self._header_widget.layout(), QHBoxLayout):
            return self._header_widget.layout()
        strip = QWidget(self)
        strip.setObjectName("CardHeader")
        Styles.apply_transparent(strip, borderless=False)
        row = QHBoxLayout(strip)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        row.addStretch(1)
        self._header_widget = strip
        self._root_layout.insertWidget(0, strip)
        return row

    def _sync_chrome(self) -> None:
        need_cb = self._selectable and self._selection_indicator == CardSelectionIndicator.CHECKBOX
        need_badge = self._selectable and self._selection_indicator == CardSelectionIndicator.CHECK_BADGE
        need_handle = self._draggable and self._show_drag_handle

        if (need_cb and self._selection_checkbox is None) or (
            need_badge and self._selection_badge is None
        ) or (need_handle and self._drag_handle is None):
            row = self._ensure_header_strip()
            if need_cb and self._selection_checkbox is None:
                self._selection_checkbox = Checkbox(
                    "", CheckboxVariant.COMPACT, visual_only=True, parent=self
                )
                row.insertWidget(0, self._selection_checkbox, 0, Qt.AlignmentFlag.AlignVCenter)
            if need_badge and self._selection_badge is None:
                badge = IconLabel("check-circle", size=16, tone=TextTone.ACCENT, parent=self)
                badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
                self._selection_badge = badge
                idx = row.indexOf(self._drag_handle) if self._drag_handle else row.count()
                row.insertWidget(max(0, idx), badge, 0, Qt.AlignmentFlag.AlignVCenter)
            if need_handle and self._drag_handle is None:
                handle = IconLabel("grip-vertical", size=15, tone=TextTone.MUTED, parent=self)
                handle.setObjectName("CardDragHandle")
                handle.setToolTip(tr("controls.card.drag_reorder_tooltip"))
                handle.setCursor(Qt.CursorShape.OpenHandCursor)
                self._drag_handle = handle
                row.addWidget(handle, 0, Qt.AlignmentFlag.AlignVCenter)

        if self._selection_checkbox is not None:
            self._selection_checkbox.setVisible(need_cb)
            self._selection_checkbox.setChecked(self._selected)
        if self._selection_badge is not None:
            self._selection_badge.setVisible(need_badge and self._selected)
        if self._drag_handle is not None:
            self._drag_handle.setVisible(need_handle)

    # ------------------------------------------------------------------
    # Hover Animation, Input & Dragging
    # ------------------------------------------------------------------
    def _animate_hover(self, hovered: bool) -> None:
        if hovered == self._hovered:
            return
        self._hovered = hovered
        target = 1.0 if hovered and self.isEnabled() and self._is_hoverable() else 0.0
        if target == 0.0 and self._hover_progress <= 0.0:
            return
        Motion.animate(
            self, b"hoverProgress", target, start=self._hover_progress, preset=MotionPresets.STATE
        )
        self.update()

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._animate_hover(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._pressed = False
        self._animate_hover(False)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.update()
        super().focusOutEvent(event)

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if event.type() == event.Type.EnabledChange and not self.isEnabled():
            self._hovered = False
            self._pressed = False
            Motion.animate(self, b"hoverProgress", 0.0, preset=MotionPresets.STATE)
            self.update()

    def _is_interactive_child(self, pos: QPoint) -> bool:
        child = self.childAt(pos)
        while child is not None and child is not self:
            if child is not self._selection_checkbox and isinstance(child, _INTERACTIVE_CHILDREN):
                return True
            child = child.parentWidget()
        return False

    def _drag_handle_hit(self, pos: QPoint) -> bool:
        if not self._draggable:
            return False
        if self._drag_handle is not None and self._drag_handle.isVisible():
            handle_rect = QRect(
                self._drag_handle.mapTo(self, QPoint(0, 0)), self._drag_handle.size()
            )
            if handle_rect.adjusted(-6, -6, 6, 6).contains(pos):
                return True
        return self._drag_anywhere

    def _activate(self) -> None:
        if not self.isEnabled():
            return
        if self._selectable:
            self.set_selected(not self._selected, emit=True)
        if self._clickable:
            self.clicked.emit()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if event.button() == Qt.MouseButton.LeftButton and self.isEnabled():
            pos = event.position().toPoint()
            if self._is_interactive_child(pos):
                super().mousePressEvent(event)
                return
            self._drag_start_pos = pos if self._drag_handle_hit(pos) else None
            if self._clickable or self._selectable:
                self._pressed = True
                self.update()
                event.accept()
                return
            if self._drag_start_pos is not None:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if (
            self._drag_start_pos is not None
            and (event.buttons() & Qt.MouseButton.LeftButton)
            and (event.position().toPoint() - self._drag_start_pos).manhattanLength()
            >= QApplication.startDragDistance()
        ):
            self._pressed = False
            hotspot = self._drag_start_pos
            self._drag_start_pos = None
            self._start_drag(hotspot)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        was_pressed = self._pressed
        self._pressed = False
        self._drag_start_pos = None
        if event.button() == Qt.MouseButton.LeftButton and was_pressed:
            self.update()
            if self.rect().contains(event.position().toPoint()):
                self._activate()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt override
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.isEnabled()
            and not self._is_interactive_child(event.position().toPoint())
        ):
            self.double_clicked.emit()
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt override
        if self.isEnabled():
            self.context_menu_requested.emit(event.globalPos())

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802 - Qt override
        if (
            self.isEnabled()
            and (self._clickable or self._selectable)
            and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        ):
            self._activate()
            event.accept()
            return
        super().keyPressEvent(event)

    def _drag_preview_pixmap(self) -> QPixmap:
        ratio = max(1.0, self.devicePixelRatioF())
        pixmap = QPixmap(max(1, int(self.width() * ratio)), max(1, int(self.height() * ratio)))
        pixmap.setDevicePixelRatio(ratio)
        pixmap.fill(Qt.GlobalColor.transparent)
        self.render(pixmap)
        return pixmap

    def _start_drag(self, hotspot: QPoint) -> None:
        if not self._draggable or not self.isEnabled():
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(CARD_DRAG_MIME, str(self._drag_id_or_payload()).encode("utf-8"))
        drag.setMimeData(mime)
        preview = self._drag_preview_pixmap()
        if not preview.isNull():
            drag.setPixmap(preview)
            drag.setHotSpot(hotspot)

        self._drag_in_flight = True
        self.drag_started.emit(self._card_id)
        self.update()
        QApplication.setOverrideCursor(Qt.CursorShape.ClosedHandCursor)
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            QApplication.restoreOverrideCursor()
            if not sip.isdeleted(self):
                self._drag_in_flight = False
                self.drag_finished.emit(self._card_id)
                self.update()

    # ------------------------------------------------------------------
    # Painting (Animated Surface, Subtle Border Shift, Accent Stripe)
    # ------------------------------------------------------------------
    def _surface_colors(self) -> tuple[QColor, QColor]:
        surface = QColor(Styles.COLOR_SURFACE)
        surface_light = QColor(Styles.COLOR_SURFACE_LIGHT)
        surface_card = QColor(Styles.COLOR_SURFACE_CARD)
        highlight = QColor(Styles.COLOR_HIGHLIGHT)

        if self._variant == CardVariant.ELEVATED:
            return surface_light, _mix_colors(surface_light, highlight, 0.45)
        if self._variant == CardVariant.SUBTLE:
            return surface_card, _mix_colors(surface_card, surface_light, 0.7)
        if self._variant == CardVariant.OUTLINE:
            return _alpha_color(Styles.COLOR_SURFACE, 0.40), _alpha_color(
                Styles.COLOR_SURFACE_LIGHT, 0.55
            )
        if self._variant == CardVariant.GHOST:
            return QColor(0, 0, 0, 0), _alpha_color(Styles.COLOR_SURFACE_LIGHT, 0.75)
        return surface, _mix_colors(surface, surface_light, 0.65)

    def _border_style(self, accent: QColor) -> tuple[QColor, float]:
        base = QColor(self._border_color or Styles.COLOR_BORDER)
        hover = QColor(self._border_color or Styles.COLOR_BORDER_LIGHT)
        selected_accent = (
            QColor(self._selection_color) if self._selection_color else accent
        )
        if not self.isEnabled():
            return _alpha_color(self._border_color or Styles.COLOR_BORDER, 0.5), 1.0
        if self._selected:
            if self._selection_indicator == CardSelectionIndicator.RING:
                return selected_accent, 1.75
            if self._selection_indicator in (
                CardSelectionIndicator.CHECKBOX,
                CardSelectionIndicator.CHECK_BADGE,
            ):
                return _mix_colors(hover, selected_accent, 0.55), 1.25
            return _mix_colors(base, hover, 0.75), 1.0
        if self._active:
            return accent, 1.5
        if self.hasFocus() and (self._clickable or self._selectable):
            return QColor(Styles.COLOR_TEXT_PRIMARY), 1.75
        if self._variant == CardVariant.GHOST and self._hover_progress <= 0.01:
            return QColor(0, 0, 0, 0), 0.0
        return _mix_colors(base, hover, self._hover_progress), 1.0

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt override
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            radius = float(self.resolved_radius())
            rect = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)

            base_bg, hover_bg = self._surface_colors()
            fill = _mix_colors(base_bg, hover_bg, self._hover_progress)
            if self._pressed:
                fill = _mix_colors(fill, QColor(Styles.COLOR_HIGHLIGHT), 0.35)

            accent = QColor(Styles.COLOR_ACCENT)
            if self._selected or self._active:
                fill_tint = (
                    QColor(self._selection_color)
                    if self._selected and self._selection_color
                    else accent
                )
                anchor = fill if fill.alpha() > 0 else QColor(Styles.COLOR_SURFACE)
                fill = _mix_colors(anchor, fill_tint, 0.08 if self._selected else 0.06)

            if self._drag_in_flight:
                painter.setOpacity(0.45)

            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, radius, radius)

            border_color, border_width = self._border_style(accent)
            if border_width > 0.0 and border_color.alpha() > 0:
                pen = QPen(border_color)
                pen.setWidthF(border_width)
                painter.setPen(pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawRoundedRect(rect, radius, radius)

            if self._accent_stripe:
                stripe_w = 3.0
                stripe_rect = QRectF(rect.left() + 1.0, rect.top() + 6.0, stripe_w, max(6.0, rect.height() - 12.0))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(accent)
                painter.drawRoundedRect(stripe_rect, stripe_w / 2.0, stripe_w / 2.0)
        finally:
            painter.end()


class CardGroup(QObject):
    """Single-select, multi-select, or non-selecting coordinator for ``Card`` instances."""

    selection_changed = pyqtSignal(list)
    card_clicked = pyqtSignal(str)

    def __init__(self, *, mode: str = "single", parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._mode = mode if mode in ("single", "multi", "none") else "single"
        self._cards: dict[str, Card] = {}
        self._selected_ids: set[str] = set()

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str) -> None:
        if mode not in ("single", "multi", "none"):
            raise ValueError(f"Unsupported CardGroup mode: {mode!r}")
        self._mode = mode
        for card in self._cards.values():
            card.set_selectable(mode != "none")
        if mode == "none":
            self.clear_selection()
        elif mode == "single" and len(self._selected_ids) > 1:
            first = next(cid for cid in self._cards if cid in self._selected_ids)
            self.set_selected_ids([first])

    def add_card(self, card: Card, card_id: str | None = None) -> None:
        cid = card_id or card.card_id
        card.card_id = cid
        if cid in self._cards:
            self.remove_card(self._cards[cid])
        self._cards[cid] = card
        card.set_selectable(self._mode != "none")
        card.toggled.connect(self._handle_card_toggled)
        card.clicked.connect(self._handle_card_clicked)
        if card.is_selected():
            if self._mode == "single":
                self.set_selected_ids([cid], emit=False)
            elif self._mode == "multi":
                self._selected_ids.add(cid)

    def remove_card(self, card: Card) -> None:
        cid = card.card_id
        removed = self._cards.pop(cid, None)
        if removed is not None and not sip.isdeleted(removed):
            try:
                removed.toggled.disconnect(self._handle_card_toggled)
                removed.clicked.disconnect(self._handle_card_clicked)
            except TypeError:
                pass
        if cid in self._selected_ids:
            self._selected_ids.discard(cid)
            self.selection_changed.emit(self.selected_ids())

    def _handle_card_toggled(self, checked: bool) -> None:
        sender = self.sender()
        if isinstance(sender, Card) and sender.card_id in self._cards:
            self._on_card_toggled(sender.card_id, checked)

    def _handle_card_clicked(self) -> None:
        sender = self.sender()
        if isinstance(sender, Card) and sender.card_id in self._cards:
            self.card_clicked.emit(sender.card_id)

    def cards(self) -> list[Card]:
        return list(self._cards.values())

    def selected_ids(self) -> list[str]:
        return [cid for cid in self._cards if cid in self._selected_ids]

    def set_selected_ids(self, ids: Iterable[str], *, emit: bool = True) -> None:
        if self._mode == "none":
            wanted: set[str] = set()
        else:
            wanted = {cid for cid in ids if cid in self._cards}
            if self._mode == "single" and len(wanted) > 1:
                first = next(cid for cid in self._cards if cid in wanted)
                wanted = {first}

        prev = self._selected_ids
        if wanted == prev:
            return
        for cid in prev - wanted:
            self._cards[cid].set_selected(False, emit=False)
        for cid in wanted - prev:
            self._cards[cid].set_selected(True, emit=False)
        self._selected_ids = wanted
        if emit:
            self.selection_changed.emit(self.selected_ids())

    def clear_selection(self, *, emit: bool = True) -> None:
        self.set_selected_ids((), emit=emit)

    def clear(self) -> None:
        for card in list(self._cards.values()):
            self.remove_card(card)

    def _on_card_toggled(self, card_id: str, checked: bool) -> None:
        if self._mode == "none" or card_id not in self._cards:
            return
        if self._mode == "single":
            if checked:
                for prev_id in list(self._selected_ids):
                    if prev_id != card_id:
                        self._cards[prev_id].set_selected(False, emit=False)
                self._selected_ids = {card_id}
            else:
                self._cards[card_id].set_selected(True, emit=False)
                self._selected_ids = {card_id}
                return
        elif checked:
            self._selected_ids.add(card_id)
        else:
            self._selected_ids.discard(card_id)
        self.selection_changed.emit(self.selected_ids())
