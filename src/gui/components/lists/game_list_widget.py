"""
Game List Widget - a paged, append-only list of analysed games.

The widget owns rendering only: the history view decides which page to load and
the database is the source of truth for totals, so filtering, sorting and
counting never run in Python over the whole table.
"""

from collections.abc import Callable

from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.components.display.label import Label
from src.gui.components.feedback.empty_state import EmptyState
from src.gui.components.lists.game_list_item_widget import GameListItemWidget
from src.gui.theme.typography import TextRole, TextTone
from src.gui.utils.smooth_scroll import SmoothScroll
from src.i18n import tr, trn


class GameListWidget(QWidget):
    """Container widget for the game list with append-only pages."""

    game_selected = pyqtSignal(object)
    game_action_requested = pyqtSignal(object, str)
    game_delete_requested = pyqtSignal(str)
    favorite_toggled = pyqtSignal(str, bool)
    tags_requested = pyqtSignal(str)
    tag_filter_requested = pyqtSignal(str)
    batch_selection_toggled = pyqtSignal(object, bool)
    load_more_requested = pyqtSignal()
    load_newer_requested = pyqtSignal()

    # Ask for the next page while the reader is still this far from the end.
    _APPEND_THRESHOLD_PX = 600
    _NEWER_THRESHOLD_PX = 220
    _OFFSCREEN_BUFFER_ROWS = 10

    def __init__(self):
        super().__init__()
        self._all_games: list = []
        self._total = 0
        self._loaded = 0
        self._rendered = 0
        self._has_older = False
        self._has_newer = False
        self._request_pending = False
        self._newer_pending = False
        self._suspend_page_requests = False
        self._materialized_rows: set[int] = set()
        self.usernames: list = []
        self.view_mode: str = "compact"  # "compact" or "detailed"
        self.analyzing_game_id: str | None = None
        self._selection_mode = False
        self._selected_ids: set[str] = set()
        self._batch_states: dict[str, str] = {}
        self._batch_active_id: str | None = None
        self._batch_locked = False
        self._theme_dirty = False
        self._materializing = False
        self._last_visible_range: tuple[int, int, int] | None = None
        self._fill_timer = QTimer(self)
        self._fill_timer.setSingleShot(True)
        self._fill_timer.setInterval(0)
        self._fill_timer.timeout.connect(self._fill_if_needed)

        from src.gui.theme import ThemeManager

        ThemeManager.instance().theme_changed.connect(self._on_theme_changed)
        ThemeManager.instance().accent_changed.connect(self._on_theme_changed)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Header Bar ───────────────────────────────────────────────────────
        self.header_bar_widget = QWidget()
        self.header_bar_widget.setObjectName("GameListHeaderBar")
        self.header_bar_widget.setMinimumHeight(44)

        header_bar_layout = QHBoxLayout(self.header_bar_widget)
        header_bar_layout.setContentsMargins(16, 0, 16, 0)

        # The result count replaces a section title that only repeated the page title.
        self.title_lbl = Label(
            trn("history.filter.count_games", 0, count="0"),
            role=TextRole.BODY,
            weight=600,
            tone=TextTone.SECONDARY,
        )
        header_bar_layout.addWidget(self.title_lbl)

        header_bar_layout.addStretch()

        # View mode toggle buttons
        self.btn_detailed = Button(
            variant=ButtonVariant.FILLED,
            size=ButtonSize.SM,
            icon="th-large",
            icon_position="only",
            checkable=True,
            tooltip=tr("history.list.detailed_tooltip"),
            on_click=lambda: self.set_view_mode("detailed"),
        )
        self.btn_detailed.setFixedSize(30, 26)
        self.btn_detailed.setAccessibleName(tr("history.list.detailed_tooltip"))

        self.btn_compact = Button(
            variant=ButtonVariant.FILLED,
            size=ButtonSize.SM,
            icon="list",
            icon_position="only",
            checkable=True,
            tooltip=tr("history.list.compact_tooltip"),
            on_click=lambda: self.set_view_mode("compact"),
        )
        self.btn_compact.setFixedSize(30, 26)
        self.btn_compact.setAccessibleName(tr("history.list.compact_tooltip"))

        header_bar_layout.addWidget(self.btn_detailed)
        header_bar_layout.addWidget(self.btn_compact)
        root.addWidget(self.header_bar_widget)

        # ── List ─────────────────────────────────────────────────────────────
        self.list_widget = QListWidget()
        self.list_widget.setObjectName("GameList")
        self.list_widget.setFrameShape(QFrame.Shape.NoFrame)
        self.list_widget.setSpacing(0)
        self.list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # Rows share one height, so the view can skip per-item size lookups.
        self.list_widget.setUniformItemSizes(True)
        SmoothScroll(self.list_widget)
        self.list_widget.itemClicked.connect(self._on_item_clicked)
        self.list_widget.installEventFilter(self)
        self.list_widget.verticalScrollBar().valueChanged.connect(self._on_scroll_changed)

        # Filtered/empty results replace the rows but keep the count header and
        # view toggles visible, so people can recover without losing context.
        self.content_stack = QStackedWidget()
        self.content_stack.addWidget(self.list_widget)
        self.empty_widget = QWidget()
        empty_layout = QVBoxLayout(self.empty_widget)
        empty_layout.setContentsMargins(24, 24, 24, 24)
        empty_layout.setSpacing(12)
        empty_layout.addStretch()
        self.empty_label = EmptyState()
        empty_layout.addWidget(self.empty_label)
        self._empty_action: Callable[[], None] | None = None
        self.empty_button = Button(
            variant=ButtonVariant.PRIMARY,
            size=ButtonSize.MD,
            on_click=self._run_empty_action,
        )
        self.empty_button.setVisible(False)
        self.empty_button.setSizePolicy(
            QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed
        )
        empty_layout.addWidget(
            self.empty_button, 0, Qt.AlignmentFlag.AlignHCenter
        )
        empty_layout.addStretch()
        self.content_stack.addWidget(self.empty_widget)
        self.content_stack.setCurrentWidget(self.list_widget)
        root.addWidget(self.content_stack, stretch=1)

        self._update_view_toggle_styles()

    # ── Data API ──────────────────────────────────────────────────────────────

    def reset(self, total: int | None = None, usernames=None):
        """Clear rendered rows and start a new result set."""
        self._fill_timer.stop()
        previous_suspend = self._suspend_page_requests
        self._suspend_page_requests = True
        try:
            self._all_games = []
            self._loaded = 0
            self._rendered = 0
            self._request_pending = False
            self._newer_pending = False
            self._materialized_rows.clear()
            self._last_visible_range = None
            self.list_widget.clear()
            self.show_list()
            if total is not None:
                self._total = max(0, int(total))
            self._has_older = self._total > 0
            self._has_newer = False
            if usernames is not None:
                self.usernames = usernames
            self._update_count()
        finally:
            self._suspend_page_requests = previous_suspend

    def append_rows(self, games):
        """Append one fetched page of ``GameAnalysis`` rows."""
        games = list(games or [])
        if not games:
            self._request_pending = False
            return
        previous_suspend = self._suspend_page_requests
        self._suspend_page_requests = True
        try:
            self.show_list()
            self._all_games.extend(games)
            self._loaded += len(games)
            self._render_from(self._rendered)
            self._request_pending = False
            if self._loaded >= self._total:
                self._has_older = False
            self._update_count()
        finally:
            self._suspend_page_requests = previous_suspend
        # If the page does not fill the viewport there is no scrollbar event to
        # ask for more, so check once the layout has settled.
        self._fill_timer.start()

    def prepend_rows(self, games):
        """Prepend newer rows while keeping the current viewport anchored."""
        games = list(games or [])
        if not games:
            self._newer_pending = False
            return 0
        anchor = self.top_anchor()
        added = len(games)
        first_item = self.list_widget.item(0)
        uniform_hint = first_item.sizeHint() if first_item is not None else None
        previous_suspend = self._suspend_page_requests
        self._suspend_page_requests = True
        try:
            self.list_widget.setUpdatesEnabled(False)
            try:
                for row, game in enumerate(games):
                    self._all_games.insert(row, game)
                    item = QListWidgetItem()
                    if uniform_hint is not None:
                        item.setSizeHint(uniform_hint)
                    self.list_widget.insertItem(row, item)
                    if uniform_hint is None:
                        widget = self._build_item_widget(game)
                        self.list_widget.setItemWidget(item, widget)
                        self._sync_row_size_hint(item, widget)
                        uniform_hint = item.sizeHint()
                        self._materialized_rows.add(row)
                self._materialized_rows = {
                    row + added for row in self._materialized_rows
                }
                self._last_visible_range = None
                self._rendered += added
                self._loaded += added
                self._newer_pending = False
                if anchor is not None:
                    self.restore_anchor(anchor)
                self._materialize_visible()
            finally:
                self.list_widget.setUpdatesEnabled(True)
                self.list_widget.viewport().update()
            self._update_count()
        finally:
            self._suspend_page_requests = previous_suspend
        return added

    def set_has_older(self, has_older: bool) -> None:
        self._has_older = bool(has_older)

    def set_has_newer(self, has_newer: bool) -> None:
        self._has_newer = bool(has_newer)

    def finish_loading(self) -> None:
        """Release request latches after any completed or failed page load."""
        self._request_pending = False
        self._newer_pending = False

    def suspend_page_requests(self, suspended: bool) -> None:
        self._suspend_page_requests = bool(suspended)

    def show_empty(
        self,
        message: str,
        action_text: str = "",
        action: Callable[[], None] | None = None,
    ) -> None:
        """Show a contextual empty state instead of the row list."""
        self.empty_label.setText(message)
        self._empty_action = action
        self.empty_button.setText(action_text)
        self.empty_button.setVisible(bool(action_text and action is not None))
        self.content_stack.setCurrentWidget(self.empty_widget)

    def show_list(self) -> None:
        self.content_stack.setCurrentWidget(self.list_widget)

    def _run_empty_action(self) -> None:
        if self._empty_action is not None:
            self._empty_action()

    def set_games(self, games, usernames=None):
        """Replace every row at once (non-paged callers and tests)."""
        games = list(games or [])
        self.reset(total=len(games), usernames=usernames)
        self.append_rows(games)

    def set_total(self, total: int):
        """Update the result count without touching rendered rows."""
        self._total = max(0, int(total))
        self._request_pending = False
        self._update_count()

    def set_row_favorite(self, game_id: str, favorite: bool) -> bool:
        """Update the favorite flag and star button without rebuilding the row."""
        favorite = bool(favorite)
        for row, existing in enumerate(self._all_games):
            if getattr(existing, "game_id", None) != game_id:
                continue
            existing.is_favorite = favorite
            item = self.list_widget.item(row)
            widget = self.list_widget.itemWidget(item) if item is not None else None
            if widget is not None and hasattr(widget, "set_favorite"):
                widget.set_favorite(favorite)
            return True
        return False

    def set_row_tags(self, game_id: str, tags) -> bool:
        """Update one row's tags and rebuild only that card if materialized."""
        clean = tuple(str(tag) for tag in (tags or ()))
        for existing in self._all_games:
            if getattr(existing, "game_id", None) != game_id:
                continue
            existing.tags = clean
            self.update_row(game_id, existing)
            return True
        return False

    def update_row(self, game_id: str, game):
        """Replace a single rendered row in place (keeps scroll position)."""
        for row, existing in enumerate(self._all_games):
            if getattr(existing, "game_id", None) != game_id:
                continue
            item = self.list_widget.item(row)
            if item is None:
                return
            self._all_games[row] = game
            if self.list_widget.itemWidget(item) is not None:
                widget = self._build_item_widget(game)
                self.list_widget.setItemWidget(item, widget)
                self._sync_row_size_hint(item, widget)
            return

    def remove_row(self, game_id: str) -> bool:
        """Remove one row after a delete and decrement the total."""
        for row, existing in enumerate(self._all_games):
            if getattr(existing, "game_id", None) != game_id:
                continue
            self.list_widget.takeItem(row)
            self._all_games.pop(row)
            self._rendered = max(0, self._rendered - 1)
            self._loaded = max(0, self._loaded - 1)
            self._total = max(0, self._total - 1)
            self._materialized_rows = {
                old_row - 1 if old_row > row else old_row
                for old_row in self._materialized_rows
                if old_row != row
            }
            self._update_count()
            return True
        return False

    @property
    def games(self):
        """Compatibility shim — the currently rendered rows."""
        return self._all_games

    @games.setter
    def games(self, value):
        self._all_games = list(value)

    @property
    def total_count(self) -> int:
        """Total rows matching the active query, from the database."""
        return self._total

    def top_anchor(self) -> tuple[str, int] | None:
        """The first visible game id and its pixel offset in the viewport."""
        if not self._all_games:
            return None
        index = self.list_widget.indexAt(QPoint(0, 1))
        if not index.isValid():
            index = self.list_widget.indexAt(QPoint(0, 0))
        row = index.row()
        if not 0 <= row < len(self._all_games):
            return None
        item = self.list_widget.item(row)
        if item is None:
            return None
        game_id = getattr(self._all_games[row], "game_id", None)
        if not game_id:
            return None
        return str(game_id), self.list_widget.visualItemRect(item).top()

    def top_game_id(self) -> str | None:
        """The id of the first visible row, used to restore scroll position."""
        anchor = self.top_anchor()
        return anchor[0] if anchor is not None else None

    def restore_anchor(self, anchor: tuple[str, int] | None) -> bool:
        """Restore a game and its sub-row pixel offset inside the viewport."""
        if anchor is None:
            return False
        game_id, offset = anchor
        return self._scroll_to_game_with_offset(str(game_id), int(offset))

    def _scroll_to_game_with_offset(self, game_id: str, offset: int) -> bool:
        for row, game in enumerate(self._all_games):
            if getattr(game, "game_id", None) != game_id:
                continue
            item = self.list_widget.item(row)
            if item is None:
                return False
            previous = self._suspend_page_requests
            self._suspend_page_requests = True
            try:
                self.list_widget.scrollToItem(
                    item, QAbstractItemView.ScrollHint.PositionAtTop
                )
                self.list_widget.doItemsLayout()
                bar = self.list_widget.verticalScrollBar()
                bar.setValue(
                    max(
                        bar.minimum(),
                        min(bar.maximum(), bar.value() - int(offset)),
                    )
                )
                self._materialize_visible()
            finally:
                self._suspend_page_requests = previous
            return True
        return False

    def scroll_to_game(self, game_id: str) -> bool:
        """Scroll so ``game_id`` sits at the top of the viewport."""
        return self._scroll_to_game_with_offset(str(game_id), 0)

    def set_view_mode(self, mode: str):
        """Switch between 'detailed' card view and 'compact' list view."""
        if mode in ("detailed", "compact") and mode != self.view_mode:
            self.view_mode = mode
            self._update_view_toggle_styles()
            # Row height changes with the mode, so re-lay out the loaded rows.
            self._rebuild()

    def set_analyzing_game_id(self, game_id: str | None):
        """Update currently analyzing game ID so the active card reflects Analyzing state."""
        if self.analyzing_game_id != game_id:
            self.analyzing_game_id = game_id
            if self._all_games:
                self._rebuild(preserve_scroll=True)

    @property
    def selection_mode(self) -> bool:
        return self._selection_mode

    def set_selection_mode(
        self,
        enabled: bool,
        selected_ids: set[str] | None = None,
        *,
        rebuild: bool = True,
    ) -> None:
        """Toggle click-to-select rendering for the batch bulk mode."""
        self._selection_mode = bool(enabled)
        self._selected_ids = set(selected_ids or ())
        if rebuild and self._all_games:
            self._rebuild(preserve_scroll=True)

    def set_selected_ids(self, selected_ids: set[str]) -> None:
        """Update check marks without rebuilding rows."""
        self._selected_ids = set(selected_ids)
        for row, game in enumerate(self._all_games):
            item = self.list_widget.item(row)
            if item is None:
                continue
            widget = self.list_widget.itemWidget(item)
            if widget is not None:
                widget.set_selected(
                    getattr(game, "game_id", None) in self._selected_ids
                )

    def page_games(self, page_size: int) -> list:
        """Rows in the page block under the viewport top."""
        if not self._all_games:
            return []
        size = max(1, int(page_size))
        index = self.list_widget.indexAt(QPoint(0, 1))
        if not index.isValid():
            index = self.list_widget.indexAt(QPoint(0, 0))
        row = index.row() if index.isValid() else 0
        start = max(0, (row // size) * size)
        return self._all_games[start : start + size]

    def set_batch_runtime(
        self,
        active_game_id: str | None,
        position: int,
        total: int,
        queued_ids: set[str] | None = None,
        *,
        locked: bool = True,
    ) -> None:
        """Badge the active/queued rows and block single-analysis actions."""
        self._batch_active_id = active_game_id
        self._batch_locked = bool(locked)
        self._batch_states = {
            game_id: tr("history.list.queued") for game_id in (queued_ids or set())
        }
        if active_game_id:
            self._batch_states[active_game_id] = tr(
                "history.list.in_batch", position=position, total=total
            )
        for row, game in enumerate(self._all_games):
            item = self.list_widget.item(row)
            if item is None:
                continue
            widget = self.list_widget.itemWidget(item)
            if widget is not None:
                self._apply_batch_state(widget, getattr(game, "game_id", None))

    def clear_batch_runtime(self) -> None:
        self._batch_states = {}
        self._batch_active_id = None
        self._batch_locked = False
        for row, game in enumerate(self._all_games):
            item = self.list_widget.item(row)
            if item is None:
                continue
            widget = self.list_widget.itemWidget(item)
            if widget is not None:
                self._apply_batch_state(widget, getattr(game, "game_id", None))

    def _apply_batch_state(self, widget, game_id: str | None) -> None:
        label = self._batch_states.get(game_id or "")
        widget.set_batch_state(
            label,
            TextTone.ENGINE_BUSY if game_id == self._batch_active_id else TextTone.MUTED,
            locked=self._batch_locked,
            active=game_id == self._batch_active_id,
        )

    def _update_view_toggle_styles(self):
        is_detailed = self.view_mode == "detailed"
        self.btn_detailed.setChecked(is_detailed)
        self.btn_compact.setChecked(not is_detailed)
        self.btn_detailed.refresh_styles()
        self.btn_compact.refresh_styles()

    # ── Rendering ─────────────────────────────────────────────────────────────

    @staticmethod
    def _sync_row_size_hint(item: QListWidgetItem, widget: QWidget) -> None:
        card_frame = getattr(widget, "card_frame", None)
        if card_frame is not None and card_frame.layout() is not None:
            card_frame.layout().invalidate()
            card_frame.layout().activate()
        if widget.layout() is not None:
            widget.layout().invalidate()
            widget.layout().activate()
        item.setSizeHint(widget.sizeHint())

    _EAGER_MATERIALIZE_CAP = 12

    def _render_from(self, start: int):
        """Render stored rows from ``start`` to the end of the list."""
        self.list_widget.setUpdatesEnabled(False)
        total = len(self._all_games)
        eager = total <= self._EAGER_MATERIALIZE_CAP
        uniform_hint = (
            self.list_widget.item(0).sizeHint()
            if start > 0 and self.list_widget.count() > 0
            else None
        )
        try:
            for index in range(start, total):
                item = QListWidgetItem()
                # Set a size hint before inserting the item. Adding an item
                # without one makes QListWidget collapse its scroll range to
                # zero and reset the viewport back to the top.
                if uniform_hint is not None:
                    item.setSizeHint(uniform_hint)
                self.list_widget.addItem(item)
                if uniform_hint is None or eager:
                    widget = self._build_item_widget(self._all_games[index])
                    self.list_widget.setItemWidget(item, widget)
                    self._materialized_rows.add(index)
                    if uniform_hint is None:
                        self._sync_row_size_hint(item, widget)
                        uniform_hint = item.sizeHint()
            if not eager:
                self._materialize_visible()
        finally:
            self.list_widget.setUpdatesEnabled(True)
            self.list_widget.viewport().update()
        self._rendered = total

    def _materialize_visible(self) -> None:
        """Build widgets only for rows currently inside (or near) the viewport."""
        if self._materializing:
            return
        count = self.list_widget.count()
        if count == 0 or not self._all_games or self.list_widget.viewport().height() <= 0:
            return
        self._materializing = True
        try:
            first_item = self.list_widget.item(0)
            row_h = max(1, first_item.sizeHint().height() if first_item else 56)
            vp_h = max(row_h * 12, self.list_widget.viewport().height())
            top_index = self.list_widget.indexAt(QPoint(10, 8))
            if not top_index.isValid():
                scroll_val = self.list_widget.verticalScrollBar().value()
                first_vis = min(count - 1, max(0, scroll_val // row_h))
            else:
                first_vis = top_index.row()
            vis_rows = (vp_h // row_h) + 6
            lo = max(0, first_vis - 4)
            hi = min(count, len(self._all_games), first_vis + vis_rows)
            vis_key = (lo, hi, count)
            if vis_key == self._last_visible_range:
                return
            self._last_visible_range = vis_key
            for row in range(lo, hi):
                item = self.list_widget.item(row)
                if item is not None and self.list_widget.itemWidget(item) is None:
                    self.list_widget.setItemWidget(
                        item, self._build_item_widget(self._all_games[row])
                    )
                    self._materialized_rows.add(row)
            self._unmaterialize_offscreen(
                max(0, first_vis - self._OFFSCREEN_BUFFER_ROWS),
                min(count, first_vis + vis_rows + self._OFFSCREEN_BUFFER_ROWS),
            )
        finally:
            self._materializing = False

    def _unmaterialize_offscreen(self, keep_lo: int, keep_hi: int) -> None:
        """Release row widgets well outside the viewport without dropping rows."""
        from PyQt6 import sip

        for row in tuple(self._materialized_rows):
            if keep_lo <= row < keep_hi:
                continue
            item = self.list_widget.item(row)
            if item is None:
                self._materialized_rows.discard(row)
                continue
            widget = self.list_widget.itemWidget(item)
            self.list_widget.removeItemWidget(item)
            if widget is not None and not sip.isdeleted(widget):
                widget.deleteLater()
            self._materialized_rows.discard(row)

    def _on_scroll_changed(self, value: int) -> None:
        if self._suspend_page_requests:
            return
        self._materialize_visible()
        self._maybe_request_newer(value)
        self._maybe_request_page(value)

    def _build_item_widget(self, game) -> GameListItemWidget:
        is_analyzing = bool(
            self.analyzing_game_id and getattr(game, "game_id", None) == self.analyzing_game_id
        )
        game_id = getattr(game, "game_id", None)
        widget = GameListItemWidget(
            game,
            self.usernames,
            view_mode=self.view_mode,
            is_analyzing=is_analyzing,
            selection_mode=self._selection_mode,
            selected=game_id in self._selected_ids,
        )
        if self._selection_mode:
            widget.setAttribute(
                Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
            )
        self._apply_batch_state(widget, game_id)
        widget.delete_requested.connect(self._on_delete_requested)
        widget.action_requested.connect(self.game_action_requested.emit)
        widget.favorite_toggled.connect(self.favorite_toggled.emit)
        widget.tags_requested.connect(self.tags_requested.emit)
        widget.tag_filter_requested.connect(self.tag_filter_requested.emit)
        return widget

    def _rebuild(self, preserve_scroll: bool = False):
        """Re-render every loaded row (view-mode switch, style refresh)."""
        anchor = self.top_anchor() if preserve_scroll else None
        rows = list(self._all_games)
        loaded = self._loaded
        has_older = self._has_older
        has_newer = self._has_newer
        self._suspend_page_requests = True
        try:
            self.list_widget.clear()
            self._materialized_rows.clear()
            self._last_visible_range = None
            self._rendered = 0
            self._all_games = []
            self.append_rows(rows)
            self._loaded = loaded
            self._has_older = has_older
            self._has_newer = has_newer
            if anchor is not None:
                self.restore_anchor(anchor)
        finally:
            self._suspend_page_requests = False

    def _maybe_request_page(self, value: int):
        """Ask the view for the next page as the reader nears the end."""
        if (
            self._suspend_page_requests
            or self._request_pending
            or not self._has_older
            or self._loaded >= self._total
        ):
            return
        bar = self.list_widget.verticalScrollBar()
        # A zero range means the list is not laid out yet: asking there would
        # fire one request per appended page.
        if bar.maximum() <= 0:
            return
        if bar.maximum() - value > self._APPEND_THRESHOLD_PX:
            return
        self._request_page()

    def _maybe_request_newer(self, value: int):
        """Ask the view for the previous page when scrolling back to the top."""
        if (
            self._suspend_page_requests
            or self._newer_pending
            or not self._has_newer
        ):
            return
        if value <= self._NEWER_THRESHOLD_PX:
            self._newer_pending = True
            self.load_newer_requested.emit()

    def _request_page(self):
        if (
            self._suspend_page_requests
            or self._request_pending
            or not self._has_older
            or self._loaded >= self._total
        ):
            return
        self._request_pending = True
        self.load_more_requested.emit()

    def _fill_if_needed(self):
        """Request another page when a page does not fill the viewport."""
        if not self._has_older or self._loaded >= self._total:
            return
        if self._suspend_page_requests:
            return
        if not self.list_widget.isVisible() or self.list_widget.viewport().height() <= 0:
            return
        if self.list_widget.verticalScrollBar().maximum() <= 0:
            self._request_page()

    def changeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().changeEvent(event)
        if (
            event.type() in (QEvent.Type.StyleChange, QEvent.Type.FontChange)
            and self._all_games
        ):
            self.sync_item_size_hints()

    def sync_item_size_hints(self) -> None:
        """Recompute item size hints after a stylesheet or font change."""
        count = self.list_widget.count()
        if count == 0:
            return
        first = self.list_widget.item(0)
        if first is not None:
            widget = self.list_widget.itemWidget(first)
            if widget is None and self._all_games:
                widget = self._build_item_widget(self._all_games[0])
                self.list_widget.setItemWidget(first, widget)
                self._materialized_rows.add(0)
            if widget is not None:
                self._sync_row_size_hint(first, widget)
                hint = first.sizeHint()
                for row in range(1, count):
                    item = self.list_widget.item(row)
                    if item is not None:
                        item.setSizeHint(hint)
        self.list_widget.doItemsLayout()
        self._materialize_visible()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._all_games:
            self._materialize_visible()

    def showEvent(self, event):  # noqa: N802 - Qt override
        super().showEvent(event)
        if self._theme_dirty:
            self._theme_dirty = False
            self.refresh_styles()
        self._materialize_visible()
        # The first page loads while the page is hidden, so top up on reveal.
        self._fill_timer.start()

    def _update_count(self):
        self.title_lbl.setText(
            trn(
                "history.filter.count_games",
                self._total,
                count=f"{self._total:,}",
            )
        )

    # ── Navigation ────────────────────────────────────────────────────────────

    def _on_delete_requested(self, game_id: str):
        """Ask the owning view to confirm and persist the deletion."""
        self.game_delete_requested.emit(game_id)

    def _on_item_clicked(self, item):
        row = self.list_widget.row(item)
        if not 0 <= row < len(self._all_games):
            return
        game = self._all_games[row]
        if self._selection_mode:
            self._toggle_selected(game)
            return
        self.game_selected.emit(game)

    def _toggle_selected(self, game) -> None:
        game_id = getattr(game, "game_id", None)
        if not game_id:
            return
        selected = game_id not in self._selected_ids
        if selected:
            self._selected_ids.add(game_id)
        else:
            self._selected_ids.discard(game_id)
        row = next(
            (
                index
                for index, existing in enumerate(self._all_games)
                if getattr(existing, "game_id", None) == game_id
            ),
            -1,
        )
        if row >= 0:
            item = self.list_widget.item(row)
            widget = self.list_widget.itemWidget(item) if item is not None else None
            if widget is not None:
                widget.set_selected(selected)
        self.batch_selection_toggled.emit(game, selected)

    def eventFilter(self, obj, event):  # noqa: N802 - Qt override
        if (
            obj is self.list_widget
            and self._selection_mode
            and event.type() == QEvent.Type.KeyPress
            and event.key()
            in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter)
        ):
            item = self.list_widget.currentItem()
            if item is not None:
                self._on_item_clicked(item)
                return True
        return super().eventFilter(obj, event)

    # ── Style refresh ─────────────────────────────────────────────────────────

    def _on_theme_changed(self, *_args) -> None:
        from PyQt6 import sip

        if sip.isdeleted(self):
            return
        if not self.isVisible():
            self._theme_dirty = True
            return
        try:
            self.refresh_styles()
        except RuntimeError:
            # The widget tree can already be gone while the app-wide theme
            # signal is still in flight.
            pass

    def refresh_styles(self):
        """Rebuild data-driven rows; list/header chrome is owned by global QSS."""
        self._theme_dirty = False
        self._update_view_toggle_styles()
        self._rebuild(preserve_scroll=True)
