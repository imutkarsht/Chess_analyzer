"""History search, filter tokens, and progressive-disclosure filter panel."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.backend.storage.game_query import (
    ANALYSIS_ANALYZED,
    ANALYSIS_PAUSED,
    ANALYSIS_UNANALYZED,
    FAVORITE_ONLY,
    OWNERSHIP_MINE,
    OWNERSHIP_OTHER,
    RESULT_DRAW,
    RESULT_LOSS,
    RESULT_WIN,
    TAG_MATCH_ALL,
    TAG_MATCH_ANY,
)
from src.backend.storage.tags_repo import normalize_tag_name
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    ChipLabel,
    FilterChip,
    FlowLayout,
    Input,
    InputSize,
    InputVariant,
    Label,
    SegmentedControl,
    Select,
    SelectSize,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.theme import Motion, MotionPresets, ThemeManager
from src.gui.utils.tag_colors import tag_colors
from src.i18n import tr, trn


class HistoryFilterBar(QWidget):
    """Search, active-filter tokens, and one disclosure panel.

    The toolbar stays deliberately small. Filter state is surfaced through
    removable tokens instead of keeping every dropdown permanently visible.
    """

    search_changed = pyqtSignal()
    filters_changed = pyqtSignal()
    sort_changed = pyqtSignal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._token_buttons: list[Button] = []
        self._available_tags: list[dict] = []
        self._tag_names: list[str] = []
        self._tag_match = TAG_MATCH_ALL
        self._root_layout = QVBoxLayout(self)
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(10)
        self._build_toolbar()
        self._build_tokens()
        self._build_panel()
        self._root_layout.addWidget(self.toolbar)
        self._root_layout.addWidget(self.token_row)
        self._root_layout.addWidget(
            self.panel, 0, Qt.AlignmentFlag.AlignLeft
        )
        self._sync_summary()
        manager = ThemeManager.instance()
        manager.theme_changed.connect(self.refresh_styles)
        manager.accent_changed.connect(self.refresh_styles)
        self.refresh_styles()

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------
    def _build_toolbar(self) -> None:
        self.toolbar = QWidget()
        layout = QHBoxLayout(self.toolbar)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        self.search_input = Input(
            placeholder=tr("history.filter.search_placeholder"),
            variant=InputVariant.SEARCH,
            size=InputSize.MD,
            clearable=True,
        )
        self.search_input.setAccessibleName(tr("history.filter.search_a11y"))
        self.search_input.setMinimumWidth(220)
        self.search_input.setMaximumWidth(380)
        self.search_input.textChanged.connect(
            lambda *_: self.search_changed.emit()
        )
        layout.addWidget(self.search_input, 1)

        self.btn_filters = Button(
            tr("history.filter.button"),
            ButtonVariant.HOLLOW,
            ButtonSize.MD,
            icon="filter",
            checkable=True,
            tooltip=tr("history.filter.button_tooltip"),
            on_click=self._toggle_panel,
        )
        self.btn_filters.setAccessibleName(tr("history.filter.button"))
        layout.addWidget(self.btn_filters)

        layout.addStretch()

        self.sort_dropdown = Select(
            [
                (tr("history.sort.newest"), "newest"),
                (tr("history.sort.oldest"), "oldest"),
                (tr("history.sort.most_moves"), "most_moves"),
                (tr("history.sort.fewest_moves"), "fewest_moves"),
            ],
            size=SelectSize.SM,
            min_width=150,
            accessible_name=tr("history.sort.a11y"),
            on_change=lambda _value: self.sort_changed.emit(),
        )
        self.sort_dropdown.setToolTip(tr("history.sort.tooltip"))
        layout.addWidget(self.sort_dropdown)

    def _build_tokens(self) -> None:
        self.token_row = QWidget()
        self.token_layout = QHBoxLayout(self.token_row)
        self.token_layout.setContentsMargins(0, 0, 0, 0)
        self.token_layout.setSpacing(8)
        self.token_row.setVisible(False)
        self.token_count_label = Label(
            "", role=TextRole.CAPTION, tone=TextTone.SECONDARY
        )
        self._result_count = 0
        self._token_effect = QGraphicsOpacityEffect(self.token_row)
        self._token_effect.setOpacity(1.0)
        self.token_row.setGraphicsEffect(self._token_effect)
        self._token_anim = None
        self._token_hide_pending = False

    def _build_panel(self) -> None:
        self.panel = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.MD,
            padding=(16, 14),
            spacing=12,
            radius=10,
            min_width=680,
            max_width=760,
            object_name="HistoryFilterPanel",
        )
        # A full-width panel turns compact filters into a wall of empty space.
        # Keep the disclosure region tied to the search/filter group instead.
        layout = self.panel.body_layout
        layout.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = Label(
            tr("history.filter.panel_title"),
            role=TextRole.BODY_STRONG,
            weight=600,
        )
        header.addWidget(title)
        header.addStretch()
        self.btn_reset = Button(
            tr("empty.history.clear_filters"),
            ButtonVariant.LINK,
            ButtonSize.SM,
            tooltip=tr("history.filter.clear_tooltip"),
            on_click=lambda: self.reset_filters(),
        )
        self.btn_reset.setAccessibleName(tr("history.filter.clear_a11y"))
        header.addWidget(self.btn_reset)
        layout.addLayout(header)

        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        self.result_filter = Select(
            [
                (tr("import.toolbar.result.all"), ""),
                (tr("history.filter.result.wins"), RESULT_WIN),
                (tr("history.filter.result.losses"), RESULT_LOSS),
                (tr("history.filter.result.draws"), RESULT_DRAW),
            ],
            size=SelectSize.MD,
            min_width=180,
            accessible_name=tr("history.filter.result_a11y"),
            on_change=lambda _value: self._on_filter_changed(),
        )
        self.result_filter.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        self.type_filter = Select(
            [
                (tr("import.toolbar.speed.all"), ""),
                (tr("settings.profile.rating.bullet"), "Bullet"),
                (tr("settings.profile.rating.blitz"), "Blitz"),
                (tr("settings.profile.rating.rapid"), "Rapid"),
                (tr("settings.profile.rating.classical"), "Classical"),
                (tr("settings.profile.rating.daily"), "Daily"),
                (tr("history.filter.speed.ultrabullet"), "UltraBullet"),
            ],
            size=SelectSize.MD,
            min_width=180,
            accessible_name=tr("history.filter.speed_a11y"),
            on_change=lambda _value: self._on_filter_changed(),
        )
        self.type_filter.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        self.source_filter = Select(
            [
                (tr("history.filter.source.all"), ""),
                (tr("settings.integrations.platform.chesscom"), "chesscom"),
                (tr("settings.integrations.platform.lichess"), "lichess"),
                (tr("history.filter.source.chess_analyzer"), "chessAnalyzer"),
                (tr("history.filter.source.file"), "file"),
            ],
            size=SelectSize.MD,
            min_width=180,
            accessible_name=tr("history.filter.source_a11y"),
            on_change=lambda _value: self._on_filter_changed(),
        )
        self.source_filter.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )

        self.analysis_filter = SegmentedControl(
            [
                (tr("import.toolbar.history.all"), ""),
                (tr("history.filter.analysis.analyzed"), ANALYSIS_ANALYZED),
                (tr("history.filter.analysis.unanalyzed"), ANALYSIS_UNANALYZED),
                (tr("history.filter.analysis.paused"), ANALYSIS_PAUSED),
            ],
            value="",
            size=ButtonSize.MD,
            expand_items=True,
        )
        self.analysis_filter.valueChanged.connect(
            self._on_filter_changed
        )
        self.analysis_filter.setAccessibleName(tr("history.filter.analysis_a11y"))

        self.ownership_filter = SegmentedControl(
            [
                (tr("import.toolbar.history.all"), ""),
                (tr("import.toolbar.result.my_games"), OWNERSHIP_MINE),
                (tr("import.toolbar.result.not_my_games"), OWNERSHIP_OTHER),
            ],
            value="",
            size=ButtonSize.MD,
            expand_items=True,
        )
        self.ownership_filter.valueChanged.connect(
            self._on_filter_changed
        )
        self.ownership_filter.setAccessibleName(tr("history.filter.ownership_a11y"))

        self.favorite_filter = SegmentedControl(
            [
                (tr("history.filter.favorite.all"), ""),
                (tr("history.filter.favorite.only"), FAVORITE_ONLY),
            ],
            value="",
            size=ButtonSize.MD,
            expand_items=True,
        )
        self.favorite_filter.valueChanged.connect(self._on_filter_changed)
        self.favorite_filter.setAccessibleName(tr("history.filter.favorite_a11y"))

        self.tag_match_control = SegmentedControl(
            [
                (tr("history.tags.match_all"), TAG_MATCH_ALL),
                (tr("history.tags.match_any"), TAG_MATCH_ANY),
            ],
            value=TAG_MATCH_ALL,
            size=ButtonSize.SM,
        )
        self.tag_match_control.setAccessibleName(tr("history.tags.match_a11y"))
        self.tag_match_control.setToolTip(tr("history.tags.match_a11y"))
        self.tag_match_control.valueChanged.connect(
            self._on_tag_match_changed
        )

        self.tags_container = QWidget()
        self.tags_container.setAccessibleName(tr("history.filter.tags.a11y"))
        self.tags_layout = FlowLayout(
            self.tags_container, horizontal_spacing=6, vertical_spacing=6
        )
        self.tags_container.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        self.tags_empty_label = Label(
            tr("history.filter.tags.empty"),
            role=TextRole.CAPTION,
            tone=TextTone.MUTED,
        )

        tags_box = QWidget()
        tags_box.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        tags_box_layout = QVBoxLayout(tags_box)
        tags_box_layout.setContentsMargins(0, 0, 0, 0)
        tags_box_layout.setSpacing(6)
        tags_header = QHBoxLayout()
        tags_header.setContentsMargins(0, 0, 0, 0)
        tags_header.setSpacing(8)
        tags_header.addWidget(
            Label(
                tr("history.filter.label.tags"),
                role=TextRole.BODY_STRONG,
                tone=TextTone.SECONDARY,
            )
        )
        tags_header.addStretch()
        tags_header.addWidget(
            Label(
                tr("history.tags.match_label"),
                role=TextRole.CAPTION,
                tone=TextTone.SECONDARY,
            )
        )
        tags_header.addWidget(self.tag_match_control)
        tags_box_layout.addLayout(tags_header)
        tags_box_layout.addWidget(self.tags_container)
        tags_box_layout.addWidget(self.tags_empty_label)

        grid.addWidget(
            self._field(tr("history.filter.label.result"), self.result_filter), 0, 0
        )
        grid.addWidget(
            self._field(tr("history.filter.label.time_class"), self.type_filter), 0, 1
        )
        grid.addWidget(
            self._field(tr("history.filter.label.source"), self.source_filter), 1, 0
        )
        grid.addWidget(
            self._field(tr("history.filter.label.games"), self.ownership_filter), 1, 1
        )
        grid.addWidget(
            self._field(tr("history.filter.label.analysis"), self.analysis_filter), 2, 0, 1, 2
        )
        grid.addWidget(
            self._field(tr("history.filter.label.show"), self.favorite_filter), 3, 0, 1, 2
        )
        grid.addWidget(tags_box, 4, 0, 1, 2)
        layout.addLayout(grid)
        self._rebuild_tag_chips()

        footer = QHBoxLayout()
        footer.addStretch()
        self.btn_done = Button(
            tr("action.done"),
            ButtonVariant.PRIMARY,
            ButtonSize.MD,
            tooltip=tr("history.filter.done_tooltip"),
            on_click=self._close_panel,
        )
        self.btn_done.setAccessibleName(tr("history.filter.done_a11y"))
        footer.addWidget(self.btn_done)
        layout.addLayout(footer)

        self.panel.setVisible(False)
        self._escape = QShortcut(QKeySequence("Escape"), self)
        self._escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._escape.activated.connect(self._close_from_keyboard)

    @staticmethod
    def _field(text: str, control: QWidget) -> QWidget:
        box = QWidget()
        box.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        label = Label(
            text,
            role=TextRole.BODY_STRONG,
            tone=TextTone.SECONDARY,
        )
        label.setBuddy(control)
        layout.addWidget(label)
        layout.addWidget(control)
        return box

    # ------------------------------------------------------------------
    # Public state
    # ------------------------------------------------------------------
    def search_text(self) -> str:
        return self.search_input.text().strip().lower()

    def panel_filters_active(self) -> bool:
        return bool(self._active_tokens())

    def filters_active(self) -> bool:
        return self.panel_filters_active() or bool(self.search_text())

    def tag_names(self) -> tuple[str, ...]:
        return tuple(self._tag_names)

    def tag_match(self) -> str:
        return self._tag_match

    def set_available_tags(self, entries) -> None:
        available: list[dict] = []
        seen: set[str] = set()
        for item in entries or ():
            if isinstance(item, dict):
                name = normalize_tag_name(item.get("name"))
                usage = max(0, int(item.get("usage_count") or 0))
            else:
                name = normalize_tag_name(item)
                usage = 0
            if not name or name.casefold() in seen:
                continue
            seen.add(name.casefold())
            available.append({"name": name, "usage_count": usage})
        for selected in self._tag_names:
            name = normalize_tag_name(selected)
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                available.append({"name": name, "usage_count": 0})
        available.sort(key=lambda entry: entry["name"].casefold())
        self._available_tags = available
        self._rebuild_tag_chips()

    def _rebuild_tag_chips(self) -> None:
        while self.tags_layout.count():
            item = self.tags_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        has_tags = bool(self._available_tags)
        self.tags_container.setVisible(has_tags)
        self.tags_empty_label.setVisible(not has_tags)
        for entry in self._available_tags:
            name = str(entry["name"])
            selected = any(
                tag.casefold() == name.casefold() for tag in self._tag_names
            )
            foreground, background = tag_colors(name)
            chip = ChipLabel(
                f"✓ #{name}" if selected else f"#{name}",
                foreground=foreground,
                background=background,
                font_size=11,
                weight=600 if selected else 500,
                padding="2px 8px",
                radius=10,
                clickable=True,
            )
            chip.setToolTip(
                tr("history.filter.tags.toggle_tooltip", tag=name)
            )
            chip.clicked.connect(
                lambda target=name: self._toggle_tag_filter(target)
            )
            self.tags_layout.addWidget(chip)

    def _toggle_tag_filter(self, name: str) -> None:
        canonical = normalize_tag_name(name)
        target = canonical.casefold()
        if any(tag.casefold() == target for tag in self._tag_names):
            self._tag_names = [
                tag for tag in self._tag_names if tag.casefold() != target
            ]
        else:
            self._tag_names.append(canonical)
        self._rebuild_tag_chips()
        self._on_filter_changed()

    def _on_tag_match_changed(self, *_args) -> None:
        value = self.tag_match_control.value()
        self._tag_match = value if value in {TAG_MATCH_ALL, TAG_MATCH_ANY} else TAG_MATCH_ALL
        if self._tag_names:
            self._on_filter_changed()
        else:
            self._sync_summary()

    def set_tag_filter(
        self,
        names,
        match: str = TAG_MATCH_ALL,
        *,
        emit: bool = True,
    ) -> None:
        clean: list[str] = []
        seen: set[str] = set()
        for raw in names or ():
            name = normalize_tag_name(raw)
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            clean.append(name)
        self._tag_names = clean
        self._tag_match = match if match in {"all", "any"} else TAG_MATCH_ALL
        self.tag_match_control.set_value(self._tag_match, emit=False)
        self._rebuild_tag_chips()
        if emit:
            self._on_filter_changed()
        else:
            self._sync_summary()

    def reset_filters(self, *, emit: bool = True) -> None:
        """Clear search and every filter; sorting is intentionally preserved."""
        self.search_input.blockSignals(True)
        self.search_input.clear()
        self.search_input.blockSignals(False)

        self.result_filter.set_current_index(0, emit=False)
        self.type_filter.set_current_index(0, emit=False)
        self.source_filter.set_current_index(0, emit=False)
        self.analysis_filter.set_value("", emit=False)
        self.ownership_filter.set_value("", emit=False)
        self.favorite_filter.set_value("", emit=False)
        self._tag_names = []
        self._tag_match = TAG_MATCH_ALL
        self.tag_match_control.set_value(TAG_MATCH_ALL, emit=False)
        self._rebuild_tag_chips()
        self._sync_summary()
        if emit:
            self.filters_changed.emit()

    def set_result_count(self, total: int) -> None:
        self._result_count = max(0, int(total))
        self._sync_count_label()

    def set_panel_open(self, open_: bool) -> None:
        self.panel.setVisible(open_)
        self.btn_filters.setChecked(open_)
        if open_:
            self._set_tokens_visible(False, animate=False)
            self.result_filter.setFocus()
        else:
            self._set_tokens_visible(
                self.panel_filters_active(), animate=True
            )

    # ------------------------------------------------------------------
    # Interaction
    # ------------------------------------------------------------------
    def _toggle_panel(self) -> None:
        self.set_panel_open(self.btn_filters.isChecked())

    def _close_panel(self) -> None:
        self.set_panel_open(False)
        self.btn_filters.setFocus()

    def _close_from_keyboard(self) -> None:
        if self.panel.isVisible():
            self._close_panel()

    def _on_filter_changed(self, *_args) -> None:
        self._sync_summary()
        self.filters_changed.emit()

    def _open_filter(self, key: str) -> None:
        self.set_panel_open(True)
        controls = {
            "result": self.result_filter,
            "speed": self.type_filter,
            "source": self.source_filter,
        }
        control = controls.get(key)
        if control is not None:
            control.setFocus()
        elif key == "analysis":
            self.analysis_filter.button(
                self.analysis_filter.value()
            ).setFocus()
        elif key == "ownership":
            self.ownership_filter.button(
                self.ownership_filter.value()
            ).setFocus()
        elif key == "favorite":
            self.favorite_filter.button(
                self.favorite_filter.value()
            ).setFocus()
        elif key.startswith("tag:"):
            self.set_panel_open(True)

    def _remove_filter(self, key: str) -> None:
        if key == "result":
            self.result_filter.set_current_index(0, emit=False)
        elif key == "speed":
            self.type_filter.set_current_index(0, emit=False)
        elif key == "source":
            self.source_filter.set_current_index(0, emit=False)
        elif key == "analysis":
            self.analysis_filter.set_value("", emit=False)
        elif key == "ownership":
            self.ownership_filter.set_value("", emit=False)
        elif key == "favorite":
            self.favorite_filter.set_value("", emit=False)
        elif key.startswith("tag:"):
            target = key.split(":", 1)[1].casefold()
            self._tag_names = [
                name for name in self._tag_names if name.casefold() != target
            ]
            self._rebuild_tag_chips()
        self._on_filter_changed()

    # ------------------------------------------------------------------
    # Active-filter summary
    # ------------------------------------------------------------------
    def _active_tokens(self) -> list[tuple[str, str, str, str]]:
        tokens: list[tuple[str, str, str, str]] = []
        result = self.result_filter.current_value()
        if result:
            colors = {
                RESULT_WIN: Styles.COLOR_RESULT_WIN,
                RESULT_LOSS: Styles.COLOR_RESULT_LOSS,
                RESULT_DRAW: Styles.COLOR_RESULT_DRAW,
            }
            tokens.append(
                (
                    "result",
                    tr("history.filter.label.result"),
                    self.result_filter.current_text(),
                    colors.get(result, Styles.COLOR_TEXT_MUTED),
                )
            )
        speed = self.type_filter.current_value()
        if speed:
            tokens.append(
                (
                    "speed",
                    tr("history.filter.label.time_class"),
                    self.type_filter.current_text(),
                    Styles.COLOR_ACCENT,
                )
            )
        source = self.source_filter.current_value()
        if source:
            tokens.append(
                (
                    "source",
                    tr("history.filter.label.source"),
                    self.source_filter.current_text(),
                    Styles.COLOR_TEXT_MUTED,
                )
            )
        analysis = self.analysis_filter.value()
        if analysis:
            labels = {
                ANALYSIS_ANALYZED: (
                    tr("history.filter.analysis.analyzed"),
                    Styles.COLOR_GOOD,
                ),
                ANALYSIS_UNANALYZED: (
                    tr("history.filter.analysis.unanalyzed"),
                    Styles.COLOR_TEXT_MUTED,
                ),
                ANALYSIS_PAUSED: (
                    tr("history.filter.analysis.paused"),
                    Styles.COLOR_INACCURACY,
                ),
            }
            label, color = labels[analysis]
            tokens.append(("analysis", tr("history.filter.label.analysis"), label, color))
        ownership = self.ownership_filter.value()
        if ownership:
            labels = {
                OWNERSHIP_MINE: (
                    tr("import.toolbar.result.my_games"),
                    Styles.COLOR_ACCENT,
                ),
                OWNERSHIP_OTHER: (
                    tr("import.toolbar.result.not_my_games"),
                    Styles.COLOR_TEXT_MUTED,
                ),
            }
            label, color = labels[ownership]
            tokens.append(("ownership", tr("history.filter.label.games"), label, color))
        if self.favorite_filter.value() == FAVORITE_ONLY:
            tokens.append(
                (
                    "favorite",
                    tr("history.filter.label.show"),
                    tr("history.filter.favorite.only"),
                    Styles.COLOR_STAR_ACTIVE,
                )
            )
        for tag in self._tag_names:
            tokens.append(
                (
                    f"tag:{tag}",
                    tr("history.filter.label.tags"),
                    tag,
                    Styles.COLOR_ACCENT,
                )
            )
        return tokens

    def _sync_summary(self) -> None:
        tokens = self._active_tokens()
        count = len(tokens)
        self.btn_filters.setText(
            tr("history.filter.button")
            if count == 0
            else tr("history.filter.button_active", count=count)
        )
        self.btn_filters.setAccessibleName(
            tr("history.filter.button")
            if count == 0
            else tr("history.filter.button_a11y_active", count=count)
        )
        self.btn_filters.setToolTip(
            tr("history.filter.button_tooltip")
            if count == 0
            else tr("history.filter.button_tooltip_active", count=count)
        )
        self._sync_count_label()
        self._rebuild_tokens(tokens)

    def _sync_count_label(self) -> None:
        count = len(self._active_tokens())
        games = trn(
            "history.filter.count_games",
            self._result_count,
            count=f"{self._result_count:,}",
        )
        filters = trn("history.filter.count_filters", count, count=count)
        self.token_count_label.setText(f"{games} · {filters}")

    def _rebuild_tokens(
        self, tokens: list[tuple[str, str, str, str]]
    ) -> None:
        # The count label is persistent; only the chips and Clear button are
        # rebuilt. Detach it before clearing so it is never deleted with them.
        self.token_layout.removeWidget(self.token_count_label)
        while self.token_layout.count():
            item = self.token_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        self._token_buttons.clear()

        if not tokens:
            self._set_tokens_visible(False)
            return

        for key, category, value, color in tokens:
            chip = FilterChip(
                f"{category}: {value}",
                dot_color=color,
                accessible_label=tr(
                    "history.filter.chip_a11y", category=category, value=value
                ),
            )
            chip.open_requested.connect(
                lambda k=key: self._open_filter(k)
            )
            chip.remove_requested.connect(
                lambda k=key: self._remove_filter(k)
            )
            self._token_buttons.append(chip)
            self.token_layout.addWidget(chip)
            chip.show()
        clear = Button(
            tr("empty.history.clear_filters"),
            ButtonVariant.LINK,
            ButtonSize.SM,
            tooltip=tr("history.filter.clear_tooltip"),
            on_click=lambda: self.reset_filters(),
        )
        clear.setAccessibleName(tr("history.filter.clear_a11y"))
        self._token_buttons.append(clear)
        self.token_layout.addWidget(clear)
        clear.show()
        self.token_layout.addStretch()
        self.token_layout.addWidget(self.token_count_label)
        self.token_count_label.show()
        self._set_tokens_visible(
            not self.panel.isVisible(), animate=True
        )

    def _set_tokens_visible(self, visible: bool, *, animate: bool = True) -> None:
        if visible and not self._active_tokens():
            visible = False
        was_visible = self.token_row.isVisible()
        if not visible and not was_visible:
            return

        Motion.stop(self._token_effect, b"opacity")
        self._token_anim = None
        self._token_hide_pending = False
        if visible:
            self.token_row.setVisible(True)
            if not animate or was_visible:
                self._token_effect.setOpacity(1.0)
                return
            self._token_effect.setOpacity(0.0)
            self._token_anim = Motion.animate(
                self._token_effect,
                b"opacity",
                1.0,
                start=0.0,
                preset=MotionPresets.DISCLOSURE,
            )
            if self._token_anim is None:
                self._token_effect.setOpacity(1.0)
            else:
                self._token_anim.finished.connect(
                    self._on_token_anim_finished
                )
            return

        if animate:
            self._token_hide_pending = True
            self._token_anim = Motion.animate(
                self._token_effect,
                b"opacity",
                0.0,
                start=self._token_effect.opacity(),
                preset=MotionPresets.DISCLOSURE,
            )
            if self._token_anim is None:
                self._on_token_anim_finished()
            else:
                self._token_anim.finished.connect(
                    self._on_token_anim_finished
                )
        else:
            self.token_row.setVisible(False)
            self._token_effect.setOpacity(1.0)

    def _on_token_anim_finished(self) -> None:
        if self._token_hide_pending:
            self._token_hide_pending = False
            self.token_row.setVisible(False)
            self._token_effect.setOpacity(1.0)

    # ------------------------------------------------------------------
    # Styling
    # ------------------------------------------------------------------
    def refresh_styles(self, *_args) -> None:
        """Panel chrome is global; only the semantic chip dots need a rebuild."""
        self.style().unpolish(self)
        self.style().polish(self)
        # Dot and tag colours come from semantic palette roles, so rebuild the
        # chips when light/dark or the accent changes.
        self._rebuild_tag_chips()
        self._sync_summary()
