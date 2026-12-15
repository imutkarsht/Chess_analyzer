# SPDX-License-Identifier: GPL-3.0-only
"""Opening-book library settings."""

from __future__ import annotations

from pathlib import Path

import chess.polyglot
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.polyglot_library import (
    BookDescriptor,
    make_book_descriptor,
)
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Checkbox,
    CheckboxVariant,
    Label,
    SegmentedControl,
    Select,
    SelectSize,
    TextRole,
    TextTone,
    ToastManager,
    confirm_dialog,
)
from src.gui.dialogs.book_inspector_dialog import open_book_inspector_overlay
from src.gui.dialogs.build_book_dialog import open_build_book_overlay
from src.i18n import tr, trn
from src.utils.format_utils import format_bytes


def _book_status_and_summary(path: str) -> tuple[bool, str]:
    file_path = Path(path)
    try:
        size = file_path.stat().st_size
    except OSError:
        return False, tr("settings.book.summary.missing")
    try:
        with chess.polyglot.open_reader(str(file_path)) as reader:
            records = len(reader)
        return True, trn(
            "settings.book.summary.records",
            records,
            records=f"{records:,}",
            size=format_bytes(size),
        )
    except (OSError, ValueError):
        return False, tr("settings.book.summary.unreadable", size=format_bytes(size))


def _book_summary(path: str) -> str:
    return _book_status_and_summary(path)[1]


class BookLibraryCard(Card):
    """One library row with enabled, priority, inspect, and remove actions."""

    enabled_changed = pyqtSignal(str, bool)
    move_requested = pyqtSignal(str, int)
    inspect_requested = pyqtSignal(str)
    remove_requested = pyqtSignal(str)

    def __init__(
        self,
        descriptor: BookDescriptor,
        summary: str,
        *,
        first: bool,
        last: bool,
        parent=None,
    ) -> None:
        super().__init__(
            card_id=descriptor.id,
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            orientation=Qt.Orientation.Horizontal,
            padding=(12, 8),
            spacing=8,
            radius=10,
            object_name="BookLibraryCard",
            parent=parent,
        )
        self.descriptor = descriptor
        self.enabled_checkbox: Checkbox

        info = QVBoxLayout()
        info.setContentsMargins(0, 0, 0, 0)
        info.setSpacing(2)
        name = Label(
            descriptor.name,
            role=TextRole.BODY,
            weight=600,
            parent=self,
        )
        path_label = Label(
            Path(descriptor.path).name,
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
            parent=self,
        )
        path_label.setToolTip(descriptor.path)
        summary_label = Label(
            summary,
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
            parent=self,
        )
        info.addWidget(name)
        info.addWidget(path_label)
        info.addWidget(summary_label)
        self.body_layout.addLayout(info, 1)

        self.enabled_checkbox = Checkbox(
            tr("settings.book.enabled"),
            CheckboxVariant.SWITCH,
            parent=self,
        )
        self.enabled_checkbox.setChecked(descriptor.enabled)
        self.enabled_checkbox.toggled.connect(
            lambda checked: self.enabled_changed.emit(
                descriptor.id, bool(checked)
            )
        )
        self.body_layout.addWidget(
            self.enabled_checkbox, 0, Qt.AlignmentFlag.AlignVCenter
        )

        self.up_btn = self._action_button(
            "chevron-up", tr("settings.book.move_up_tooltip"), first
        )
        self.up_btn.clicked.connect(
            lambda: self.move_requested.emit(descriptor.id, -1)
        )
        self.body_layout.addWidget(self.up_btn)

        self.down_btn = self._action_button(
            "chevron-down", tr("settings.book.move_down_tooltip"), last
        )
        self.down_btn.clicked.connect(
            lambda: self.move_requested.emit(descriptor.id, 1)
        )
        self.body_layout.addWidget(self.down_btn)

        self.inspect_btn = self._action_button(
            "search", tr("settings.book.inspect_tooltip"), False
        )
        self.inspect_btn.clicked.connect(
            lambda: self.inspect_requested.emit(descriptor.id)
        )
        self.body_layout.addWidget(self.inspect_btn)

        self.remove_btn = self._action_button(
            "trash-alt", tr("settings.book.remove_tooltip"), False
        )
        self.remove_btn.set_danger(True)
        self.remove_btn.clicked.connect(
            lambda: self.remove_requested.emit(descriptor.id)
        )
        self.body_layout.addWidget(self.remove_btn)

    def _action_button(self, icon: str, tooltip: str, disabled: bool):
        button = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.XS,
            icon=icon,
            icon_position="only",
            tooltip=tooltip,
            parent=self,
        )
        button.setEnabled(not disabled)
        return button


class BookSettings(QGroupBox):
    """Manage the Polyglot book library and lookup mode."""

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.book.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self._cards: list[BookLibraryCard] = []
        self._descriptors: list[BookDescriptor] = []
        self.setup_ui()
        self.reload_from_config()

    def setup_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(10)

        self.subtitle = Label(
            tr("settings.book.subtitle"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        outer.addWidget(self.subtitle)

        controls = QHBoxLayout()
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(10)
        self.add_btn = Button(
            tr("settings.book.add_btn"),
            ButtonVariant.FILLED,
            icon="folder-open",
            tooltip=tr("settings.book.add_tooltip"),
            on_click=self._add_book,
            parent=self,
        )
        self.add_btn.setMaximumWidth(150)
        controls.addWidget(self.add_btn)
        self.build_btn = Button(
            tr("settings.book.build_btn"),
            ButtonVariant.HOLLOW,
            icon="file-import",
            tooltip=tr("settings.book.build_tooltip"),
            on_click=self._build_book,
            parent=self,
        )
        self.build_btn.setMaximumWidth(170)
        controls.addWidget(self.build_btn)

        self.lookup_label = Label(
            tr("settings.book.lookup_label"), role=TextRole.MICRO, tone=TextTone.MUTED
        )
        controls.addWidget(self.lookup_label)
        self.lookup_control = SegmentedControl(
            (
                (tr("settings.book.lookup.first"), "first"),
                (tr("settings.book.lookup.merge"), "merge"),
            ),
            value=self.config_manager.polyglot_lookup_mode,
            parent=self,
        )
        self.lookup_control.valueChanged.connect(self._on_lookup_changed)
        controls.addWidget(self.lookup_control)
        controls.addStretch(1)
        outer.addLayout(controls)

        active_row = QHBoxLayout()
        active_row.setContentsMargins(0, 0, 0, 0)
        active_row.setSpacing(8)
        self.active_label = Label(
            tr("settings.book.active_label"), role=TextRole.MICRO, tone=TextTone.MUTED
        )
        active_row.addWidget(self.active_label)
        self.active_select = Select(
            [(tr("settings.book.active_all"), "")],
            value="",
            size=SelectSize.SM,
            min_width=200,
            on_change=self._on_active_changed,
            parent=self,
        )
        active_row.addWidget(self.active_select)
        active_row.addStretch(1)
        outer.addLayout(active_row)

        self.list_container = QWidget()
        from src.gui.styles import Styles

        Styles.apply_transparent(self.list_container)
        self.list_layout = QVBoxLayout(self.list_container)
        self.list_layout.setContentsMargins(0, 0, 0, 0)
        self.list_layout.setSpacing(6)
        outer.addWidget(self.list_container)

        self.empty_label = Label(
            tr("settings.book.empty"),
            role=TextRole.CAPTION,
            tone=TextTone.MUTED,
            wrap=True,
        )
        outer.addWidget(self.empty_label)
        outer.addStretch(1)

    # ------------------------------------------------------------------
    # Config
    # ------------------------------------------------------------------
    def _raw_books(self) -> list[dict]:
        books = self.config_manager.polyglot_books
        return [dict(book) for book in books if isinstance(book, dict)]

    def _descriptor(self, raw: dict) -> BookDescriptor | None:
        path = str(raw.get("path", "") or "").strip()
        if not path:
            return None
        base = make_book_descriptor(
            str(raw.get("name", "") or ""),
            path,
            enabled=bool(raw.get("enabled", True)),
        )
        return BookDescriptor(
            id=str(raw.get("id", "") or base.id),
            name=base.name,
            path=base.path,
            enabled=base.enabled,
        )

    def _save_books(self, books: list[dict]) -> None:
        active = self.config_manager.polyglot_active_book
        if not any(
            book.get("id") == active and book.get("enabled", True)
            for book in books
        ):
            active = ""
        self.config_manager.set("polyglot_books", books)
        self.config_manager.set("polyglot_active_book", active)
        self.reload_from_config()

    def _add_book(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("settings.book.file_dialog_title"),
            "",
            tr("settings.book.file_dialog_filter"),
        )
        if not path:
            return
        resolved = str(Path(path).expanduser())
        existing = self._raw_books()
        if any(str(book.get("path", "")) == resolved for book in existing):
            ToastManager.info(self, tr("settings.book.already_added_toast"))
            return
        ok, _summary = _book_status_and_summary(resolved)
        if not ok:
            ToastManager.error(self, tr("settings.book.unreadable_toast"))
            return

        descriptor = make_book_descriptor(Path(resolved).stem, resolved)
        existing.append(
            {
                "id": descriptor.id,
                "name": descriptor.name,
                "path": descriptor.path,
                "enabled": True,
            }
        )
        self._save_books(existing)
        ToastManager.success(
            self, tr("settings.book.added_toast", name=descriptor.name)
        )

    def _build_book(self) -> None:
        open_build_book_overlay(self, on_add=self._add_built_book)

    def _add_built_book(self, path: str) -> None:
        resolved = str(Path(path).expanduser())
        books = self._raw_books()
        if any(str(book.get("path", "")) == resolved for book in books):
            ToastManager.info(self, tr("settings.book.already_added_short_toast"))
            return
        descriptor = make_book_descriptor(Path(resolved).stem, resolved)
        books.append(
            {
                "id": descriptor.id,
                "name": descriptor.name,
                "path": descriptor.path,
                "enabled": True,
            }
        )
        self._save_books(books)
        ToastManager.success(
            self, tr("settings.book.added_toast", name=descriptor.name)
        )

    def _remove_book(self, book_id: str) -> None:
        descriptor = next(
            (item for item in self._descriptors if item.id == book_id), None
        )
        if descriptor is None:
            return
        if not confirm_dialog(
            self,
            tr("settings.book.remove_confirm_title"),
            tr("settings.book.remove_confirm_body", name=descriptor.name),
            confirm_label=tr("settings.book.remove_confirm_btn"),
        ):
            return
        books = [book for book in self._raw_books() if book.get("id") != book_id]
        self._save_books(books)

    def _move_book(self, book_id: str, offset: int) -> None:
        books = self._raw_books()
        index = next(
            (i for i, book in enumerate(books) if book.get("id") == book_id),
            -1,
        )
        target = index + offset
        if index < 0 or not 0 <= target < len(books):
            return
        books[index], books[target] = books[target], books[index]
        self._save_books(books)

    def _set_enabled(self, book_id: str, enabled: bool) -> None:
        books = self._raw_books()
        for book in books:
            if book.get("id") == book_id:
                book["enabled"] = enabled
                break
        self._save_books(books)

    def _on_lookup_changed(self, value: str) -> None:
        if value in {"first", "merge"}:
            self.config_manager.set("polyglot_lookup_mode", value)

    def _on_active_changed(self, book_id) -> None:
        self.config_manager.set("polyglot_active_book", str(book_id or ""))

    def _inspect_book(self, book_id: str) -> None:
        descriptor = next(
            (item for item in self._descriptors if item.id == book_id), None
        )
        if descriptor is None:
            return
        open_book_inspector_overlay(
            self,
            descriptor.name,
            descriptor.path,
        )

    # ------------------------------------------------------------------
    # Rebuild
    # ------------------------------------------------------------------
    def reload_from_config(self) -> None:
        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards = []
        self._descriptors = []
        raw_books = self._raw_books()
        active = self.config_manager.polyglot_active_book

        for index, raw in enumerate(raw_books):
            descriptor = self._descriptor(raw)
            if descriptor is None:
                continue
            self._descriptors.append(descriptor)
            card = BookLibraryCard(
                descriptor,
                _book_summary(descriptor.path),
                first=index == 0,
                last=index == len(raw_books) - 1,
                parent=self.list_container,
            )
            card.enabled_changed.connect(self._set_enabled)
            card.move_requested.connect(self._move_book)
            card.inspect_requested.connect(self._inspect_book)
            card.remove_requested.connect(self._remove_book)
            self.list_layout.addWidget(card)
            self._cards.append(card)

        has_books = bool(self._descriptors)
        self.empty_label.setVisible(not has_books)
        self.lookup_label.setVisible(has_books)
        self.lookup_control.setVisible(has_books)
        self.active_label.setVisible(has_books)
        self.active_select.setVisible(has_books)
        options = [(tr("settings.book.active_all"), "")] + [
            (descriptor.name, descriptor.id) for descriptor in self._descriptors
        ]
        self.active_select.set_options(options, preserve_value=False)
        if active not in {descriptor.id for descriptor in self._descriptors}:
            active = ""
        self.active_select.set_current_index(
            self.active_select.find_value(active), emit=False
        )
        mode = self.config_manager.polyglot_lookup_mode
        self.lookup_control.set_value(mode, emit=False)

    # ------------------------------------------------------------------
    # SettingsView hooks
    # ------------------------------------------------------------------
    def validate_polyglot_path(self) -> None:
        """Compatibility hook called after Settings saves."""
        self.reload_from_config()

    def set_advanced_visible(self, visible: bool) -> None:
        self.setVisible(visible)

    def refresh_styles(self, *args, **kwargs) -> None:
        self.setProperty("settingsCard", True)
        self.lookup_control.refresh_styles()
        self.active_select.refresh_styles()
        self.add_btn.refresh_styles()
        self.build_btn.refresh_styles()
        for card in self._cards:
            card.refresh_styles()
