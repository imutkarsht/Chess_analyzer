# SPDX-License-Identifier: GPL-3.0-only
"""Minimal comma-driven tag editor for History cards."""

from __future__ import annotations

from collections.abc import Iterable

from PyQt6.QtCore import QEvent, QRect, QSize, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.backend.storage.tags_repo import MAX_TAGS_PER_GAME, normalize_tag_name
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    ChipLabel,
    Input,
    InputSize,
    InputVariant,
    Label,
    TextRole,
    TextTone,
)
from src.gui.utils.tag_colors import tag_colors
from src.i18n import tr


class FlowLayout(QLayout):
    """Left-to-right wrapping layout for variable-width tag chips."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        horizontal_spacing: int = 6,
        vertical_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list = []
        self._h_space = horizontal_spacing
        self._v_space = vertical_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802 - Qt override
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802 - Qt override
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802 - Qt override
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802 - Qt override
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802 - Qt override
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 - Qt override
        return self._do_layout(QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 - Qt override
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt override
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802 - Qt override
        size = QSize()
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            size = size.expandedTo(item.sizeHint())
        margins = self.contentsMargins()
        return size + QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(),
            margins.top(),
            -margins.right(),
            -margins.bottom(),
        )
        x = effective.x()
        y = effective.y()
        line_height = 0
        for item in self._items:
            widget = item.widget()
            if widget is not None and widget.isHidden():
                continue
            hint = item.sizeHint()
            if widget is not None and bool(widget.property("fullRow")):
                if x > effective.x():
                    y += line_height + self._v_space
                    x = effective.x()
                    line_height = 0
                width = max(effective.width(), 1)
                height = hint.height()
                if widget.hasHeightForWidth():
                    height = max(height, widget.heightForWidth(width))
                if not test_only:
                    item.setGeometry(QRect(effective.x(), y, width, height))
                y += height + self._v_space
                x = effective.x()
                line_height = 0
                continue
            if x > effective.x() and x + hint.width() > effective.right() + 1:
                x = effective.x()
                y += line_height + self._v_space
                line_height = 0
            if not test_only:
                item.setGeometry(
                    QRect(x, y, hint.width(), hint.height())
                )
            x += hint.width() + self._h_space
            line_height = max(line_height, hint.height())
        if line_height == 0 and y > effective.y():
            y -= self._v_space
        return y + line_height - rect.y() + margins.bottom()


class TagPickerPanel(QWidget):
    """Controlled tag editor for History cards with colored chips and delete."""

    tags_changed = pyqtSignal(object)
    delete_requested = pyqtSignal(str)
    tag_create_requested = pyqtSignal(str)
    limit_reached = pyqtSignal(str)

    def __init__(
        self,
        available: Iterable[dict],
        selected: Iterable[str] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._available: list[dict] = []
        self._selected: list[str] = []
        self._pending_delete: str | None = None
        self._status_text = ""
        self._set_entries(available, selected)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.input = Input(
            placeholder=tr("history.tags.add_placeholder"),
            variant=InputVariant.SEARCH,
            size=InputSize.MD,
            clearable=True,
            on_change=self._on_input_changed,
            on_submit=self._on_submit,
            parent=self,
        )
        self.input.setAccessibleName(tr("history.tags.search_a11y"))
        self.input.installEventFilter(self)
        root.addWidget(self.input)

        self.limit_label = Label(
            tr("history.tags.max_reached", count=MAX_TAGS_PER_GAME),
            role=TextRole.CAPTION,
            tone=TextTone.MUTED,
        )
        self.limit_label.setVisible(False)
        root.addWidget(self.limit_label)

        self.status_label = Label(
            "",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        self.status_label.setVisible(False)
        root.addWidget(self.status_label)

        self.options_container = QWidget()
        self.options_layout = FlowLayout(
            self.options_container, horizontal_spacing=6, vertical_spacing=6
        )
        self.options_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        root.addWidget(self.options_container)

        self.empty_label = Label(
            "", role=TextRole.CAPTION, tone=TextTone.MUTED, wrap=True
        )
        root.addWidget(self.empty_label)

        self._rebuild()

    # ── State ─────────────────────────────────────────────────────────────────

    @staticmethod
    def _normalize_available(available: Iterable[dict]) -> list[dict]:
        result: list[dict] = []
        seen: set[str] = set()
        for item in available or ():
            if isinstance(item, dict):
                name = normalize_tag_name(item.get("name"))
                usage = max(0, int(item.get("usage_count") or 0))
            else:
                name = normalize_tag_name(item)
                usage = 0
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            result.append({"name": name, "usage_count": usage})
        result.sort(key=lambda entry: entry["name"].casefold())
        return result

    def _canonical(self, name: object) -> str:
        clean = normalize_tag_name(name)
        for entry in self._available:
            if entry["name"].casefold() == clean.casefold():
                return str(entry["name"])
        return clean

    def _set_entries(self, available, selected) -> None:
        self._available = self._normalize_available(available)
        selected_names: list[str] = []
        seen: set[str] = set()
        for raw in selected or ():
            canonical = self._canonical(raw)
            if not canonical:
                continue
            if not any(
                entry["name"].casefold() == canonical.casefold()
                for entry in self._available
            ):
                self._available.append(
                    {"name": canonical, "usage_count": 0}
                )
            if canonical.casefold() not in seen:
                seen.add(canonical.casefold())
                selected_names.append(canonical)
        self._available.sort(key=lambda entry: entry["name"].casefold())
        self._selected = selected_names

    def set_state(self, available: Iterable[dict], selected: Iterable[str]) -> None:
        self._set_entries(available, selected)
        self._pending_delete = None
        self._rebuild()

    def selected_tags(self) -> tuple[str, ...]:
        return tuple(self._selected)

    def _set_limit_status(self, names: list[str], *, created: bool) -> None:
        display = ", ".join(f"#{name}" for name in names)
        if created:
            self._status_text = tr(
                "history.tags.created_not_applied", name=display
            )
        else:
            self._status_text = tr(
                "history.tags.limit_blocked",
                count=MAX_TAGS_PER_GAME,
                name=display,
            )

    def _emit_pending(
        self, changed: bool, unapplied: list[str], blocked: list[str]
    ) -> None:
        if unapplied:
            self._set_limit_status(unapplied, created=True)
        elif blocked:
            self._set_limit_status(blocked, created=False)
        self._rebuild()
        if changed:
            self.tags_changed.emit(self.selected_tags())
        for name in unapplied:
            self.tag_create_requested.emit(name)
        if unapplied or blocked:
            self.limit_reached.emit((unapplied or blocked)[0])

    def flush_pending(self) -> None:
        changed, unapplied, blocked = self._commit_text(self.input.text())
        if self.input.text():
            self.input.blockSignals(True)
            self.input.clear()
            self.input.blockSignals(False)
        self._emit_pending(changed, unapplied, blocked)

    def _is_selected(self, name: str) -> bool:
        target = normalize_tag_name(name).casefold()
        return any(tag.casefold() == target for tag in self._selected)

    def _at_limit(self) -> bool:
        return len(self._selected) >= MAX_TAGS_PER_GAME

    # ── Rendering ─────────────────────────────────────────────────────────────

    @staticmethod
    def _cleanup_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()

    def _confirm_item(self, entry: dict) -> QWidget:
        tag = str(entry["name"])
        container = QWidget()
        container.setProperty("fullRow", True)
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(
            Label(
                tr("history.tags.delete_confirm", name=tag),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
                wrap=True,
            ),
            1,
        )
        layout.addWidget(
            Button(
                tr("action.cancel"),
                ButtonVariant.LINK,
                ButtonSize.XS,
                on_click=lambda _checked=False, target=tag: self._cancel_delete(
                    target
                ),
                parent=container,
            )
        )
        layout.addWidget(
            Button(
                tr("action.delete"),
                ButtonVariant.HOLLOW,
                ButtonSize.XS,
                danger=True,
                on_click=lambda _checked=False, target=tag: self._confirm_delete(
                    target
                ),
                parent=container,
            )
        )
        return container

    def _option_item(self, entry: dict) -> QWidget:
        tag = str(entry["name"])
        if self._pending_delete == tag.casefold():
            return self._confirm_item(entry)
        selected = self._is_selected(tag)
        foreground, background = tag_colors(tag)
        chip = ChipLabel(
            f"✓ #{tag}  ×" if selected else f"#{tag}  ×",
            foreground=foreground,
            background=background,
            font_size=11,
            weight=600 if selected else 500,
            padding="2px 8px",
            radius=10,
            clickable=True,
            closeable=True,
        )
        chip.setToolTip(tr("history.tags.chip_tooltip"))
        chip.clicked.connect(lambda target=tag: self._toggle_tag(target))
        chip.closed.connect(lambda target=tag: self._request_delete(target))
        return chip

    def _rebuild(self) -> None:
        self._cleanup_layout(self.options_layout)
        self.limit_label.setVisible(self._at_limit())
        if self._status_text and not self._at_limit():
            self._status_text = ""
        self.status_label.setText(self._status_text)
        self.status_label.setVisible(bool(self._status_text))
        query = self.input.text().strip().casefold()
        visible_entries: list[dict] = []
        for entry in self._available:
            name = str(entry["name"])
            if self._pending_delete == name.casefold():
                visible_entries.append(entry)
                continue
            if query and query not in name.casefold():
                continue
            visible_entries.append(entry)
        for entry in visible_entries:
            self.options_layout.addWidget(self._option_item(entry))
        if visible_entries:
            self.empty_label.setVisible(False)
        elif not self._available:
            self.empty_label.setText(tr("history.tags.no_tags_yet"))
            self.empty_label.setVisible(True)
        else:
            self.empty_label.setText(tr("history.tags.no_matches_create"))
            self.empty_label.setVisible(True)

    # ── Interaction ───────────────────────────────────────────────────────────

    def _commit_text(self, raw: str) -> tuple[bool, list[str], list[str]]:
        changed = False
        unapplied: list[str] = []
        blocked: list[str] = []
        for piece in str(raw or "").split(","):
            name = normalize_tag_name(piece)
            if not name:
                continue
            existing = next(
                (
                    entry["name"]
                    for entry in self._available
                    if entry["name"].casefold() == name.casefold()
                ),
                None,
            )
            canonical = str(existing) if existing else ""
            created = False
            if not canonical:
                canonical = name
                self._available.append({"name": canonical, "usage_count": 0})
                self._available.sort(key=lambda entry: entry["name"].casefold())
                created = True
            if self._is_selected(canonical):
                continue
            if self._at_limit():
                target = unapplied if created else blocked
                if canonical not in target:
                    target.append(canonical)
                continue
            self._selected.append(canonical)
            changed = True
        return changed, unapplied, blocked

    def _emit(self) -> None:
        self._rebuild()
        self.tags_changed.emit(self.selected_tags())

    def _on_input_changed(self, text: str) -> None:
        if "," in text:
            pieces = text.split(",")
            changed = False
            unapplied: list[str] = []
            blocked: list[str] = []
            for piece in pieces[:-1]:
                piece_changed, piece_unapplied, piece_blocked = (
                    self._commit_text(piece)
                )
                changed = changed or piece_changed
                unapplied.extend(piece_unapplied)
                blocked.extend(piece_blocked)
            remainder = pieces[-1]
            self.input.blockSignals(True)
            self.input.setText(remainder)
            self.input.blockSignals(False)
            self._emit_pending(changed, unapplied, blocked)
            return
        self._rebuild()

    def _on_submit(self) -> None:
        changed, unapplied, blocked = self._commit_text(self.input.text())
        self.input.blockSignals(True)
        self.input.clear()
        self.input.blockSignals(False)
        self._emit_pending(changed, unapplied, blocked)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if (
            obj is self.input
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Backspace
            and not self.input.text().strip()
            and self._selected
        ):
            self._selected.pop()
            self._emit()
            return True
        return super().eventFilter(obj, event)

    def _toggle_tag(self, name: str) -> None:
        canonical = self._canonical(name)
        if not canonical:
            return
        if self._is_selected(canonical):
            self._remove_selected(canonical)
            return
        if self._at_limit():
            self._set_limit_status([canonical], created=False)
            self._rebuild()
            self.limit_reached.emit(canonical)
            return
        self._selected.append(canonical)
        self._emit()

    def _remove_selected(self, name: str) -> None:
        target = normalize_tag_name(name).casefold()
        before = len(self._selected)
        self._selected = [
            tag for tag in self._selected if tag.casefold() != target
        ]
        if len(self._selected) != before:
            self._emit()

    def _request_delete(self, name: str) -> None:
        canonical = self._canonical(name)
        if not canonical:
            return
        entry = next(
            (
                item
                for item in self._available
                if item["name"].casefold() == canonical.casefold()
            ),
            None,
        )
        if entry is not None and int(entry.get("usage_count") or 0) > 0:
            self._pending_delete = canonical.casefold()
            self._rebuild()
            return
        self.delete_requested.emit(canonical)

    def _confirm_delete(self, name: str) -> None:
        self._pending_delete = None
        self.delete_requested.emit(name)

    def _cancel_delete(self, _name: str) -> None:
        self._pending_delete = None
        self._rebuild()


__all__ = ["FlowLayout", "TagPickerPanel"]
