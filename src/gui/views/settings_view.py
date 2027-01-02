"""
Settings View
Coordinates lay out of settings block sections and handles global settings saving.
"""
from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidgetItem,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.config.analysis_presets import MANAGED_KEYS, PRESET_KEYS, resolve_preset
from src.config.settings_schema import SETTINGS
from src.gui.components import (
    Button,
    ButtonVariant,
    Input,
    InputSize,
    InputVariant,
    Label,
    ListView,
    TextRole,
    ToastManager,
)
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.views.settings import (
    AnalysisPresetSettings,
    ApiSettings,
    BackupSettings,
    BoardPiecesSettings,
    BookSettings,
    CoachSettings,
    DangerSettings,
    DashboardLayoutSettings,
    DisplaySettings,
    EngineSettings,
    FullAnalysisSettings,
    LinksSettings,
    LiveAnalysisSettings,
    MaintenanceSettings,
    PlayerSettings,
    PlaySettings,
    RetentionSettings,
    ShortcutSettings,
    SoundSettings,
    StorageSettings,
    ThemeAccentSettings,
    TourSettings,
    WindowLayoutSettings,
)
from src.i18n import tr
from src.utils.config import ConfigManager

_PAGE_SPECS = (
    ("analysis", lambda: tr("settings.category.analysis")),
    ("play_learn", lambda: tr("settings.category.play_learn")),
    ("appearance", lambda: tr("settings.category.appearance")),
    ("board_sound", lambda: tr("settings.category.board_sound")),
    ("ai_coach", lambda: tr("settings.category.ai_coach")),
    ("integrations", lambda: tr("settings.category.integrations")),
    ("data_storage", lambda: tr("settings.category.data_storage")),
    ("keyboard", lambda: tr("settings.category.keyboard")),
    ("about_links", lambda: tr("settings.category.about_links")),
)
_CATEGORY_TO_PAGE_ID = {
    "analysis": "analysis",
    "play_learn": "play_learn",
    "opening_explorer": "analysis",
    "appearance": "appearance",
    "board_sound": "board_sound",
    "general": "appearance",
    "integrations": "integrations",
    "ai_coach": "ai_coach",
    "keyboard": "keyboard",
    "data_storage": "data_storage",
    "Analysis": "analysis",
    "Play & Learn": "play_learn",
    "Opening Explorer": "analysis",
    "Appearance": "appearance",
    "Board & Sound": "board_sound",
    "General": "appearance",
    "Integrations": "integrations",
    "AI Coach": "ai_coach",
    "AI & Coaching": "ai_coach",
    "Data & Storage": "data_storage",
    "Keyboard": "keyboard",
    "About & Links": "about_links",
}
_PAGE_SEARCH_EXTRAS = {
    "analysis": lambda: tr("settings.search.analysis"),
    "play_learn": lambda: tr("settings.search.play_learn"),
    "appearance": lambda: tr("settings.search.appearance"),
    "board_sound": lambda: tr("settings.search.board_sound"),
    "ai_coach": lambda: tr("settings.search.ai_coach"),
    "integrations": lambda: tr("settings.search.integrations"),
    "data_storage": lambda: tr("settings.search.data_storage"),
    "keyboard": lambda: tr("settings.search.keyboard"),
    "about_links": lambda: tr("settings.search.about_links"),
}


class _CurrentPageStack(QStackedWidget):
    """A stacked widget whose size hint follows the visible page.

    ``QStackedWidget`` reports the maximum size hint across every page it holds,
    so a short settings page still inherited the height of the tallest one and
    the scroll area could be scrolled past the end of the visible content.
    """

    def sizeHint(self):  # noqa: N802 - Qt override
        page = self.currentWidget()
        return page.sizeHint() if page is not None else super().sizeHint()

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        page = self.currentWidget()
        return page.minimumSizeHint() if page is not None else super().minimumSizeHint()

    def hasHeightForWidth(self):  # noqa: N802 - Qt override
        # Settings pages scroll vertically, so height-for-width is the wrong
        # model here: QStackedLayout would size the panel from the tallest page
        # instead of the visible one.
        return False


class SettingsView(QWidget):
    engine_path_changed = pyqtSignal(str)
    engine_settings_changed = pyqtSignal()  # emitted when Threads/Hash change
    llm_config_changed = pyqtSignal()   # emitted after LLM settings are saved
    usernames_changed = pyqtSignal()
    sidebar_prefs_changed = pyqtSignal()
    appearance_prefs_changed = pyqtSignal()  # history default layout etc.
    analysis_prefs_changed = pyqtSignal()  # cache / engine-lines shortcuts changed
    play_prefs_changed = pyqtSignal()  # Play vs Engine stats inclusion changed

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.config_manager = ConfigManager()
        self._applying_analysis_preset = False
        self._sync_height_timer = QTimer(self)
        self._sync_height_timer.setSingleShot(True)
        self._sync_height_timer.setInterval(60)
        self._sync_height_timer.timeout.connect(self._sync_page_height)

        # Main layout for the widget itself (contains header and scroll area)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header Bar Container (chrome owned by the global template)
        self.header_bar = QFrame()
        self.header_bar.setObjectName("SettingsHeaderBar")
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(40, 12, 40, 12)

        # Title
        self.header_lbl = Label(tr("settings.view.title"), role=TextRole.PAGE_TITLE)
        header_layout.addWidget(self.header_lbl)

        header_layout.addStretch()

        # Mode toggle
        self._mode = self.config_manager.settings_mode
        self.mode_toggle_btn = self._create_mode_toggle()
        header_layout.addWidget(self.mode_toggle_btn)
        header_layout.addSpacing(12)

        # Create Save settings button
        self.save_settings_btn = self._create_save_button()
        header_layout.addWidget(self.save_settings_btn)

        main_layout.addWidget(self.header_bar)

        # Body: the category rail stays fixed while only the options panel
        # scrolls, so navigation remains visible on long pages.
        self.content_container = QWidget()
        Styles.apply_background(self.content_container)

        content_layout = QHBoxLayout(self.content_container)
        content_layout.setContentsMargins(24, 20, 24, 24)
        content_layout.setSpacing(24)

        # Left category rail
        rail = QWidget()
        self.category_rail = rail
        self._apply_rail_width()
        ThemeManager.instance().theme_changed.connect(self._apply_rail_width)
        rail_layout = QVBoxLayout(rail)
        rail_layout.setContentsMargins(0, 0, 0, 0)
        rail_layout.setSpacing(10)

        self.search_input = Input(
            placeholder=tr("settings.view.search_placeholder"),
            variant=InputVariant.SEARCH,
            size=InputSize.MD,
        )
        self.search_input.textChanged.connect(self._filter_categories)
        rail_layout.addWidget(self.search_input)

        self.category_list = ListView()
        rail_layout.addWidget(self.category_list, 1)
        content_layout.addWidget(rail)

        # Right pages inside a distinct surface panel so the options area
        # reads as a separate region from the navigation rail.
        self.settings_panel = QFrame()
        self.settings_panel.setObjectName("SettingsPanel")
        panel_layout = QVBoxLayout(self.settings_panel)
        panel_layout.setContentsMargins(28, 24, 28, 28)
        panel_layout.setSpacing(0)

        self.pages = _CurrentPageStack()
        self.pages.setStyleSheet("QStackedWidget { background: transparent; }")
        self.pages.currentChanged.connect(self._sync_page_height)
        panel_layout.addWidget(self.pages)

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        Styles.apply_background(self.scroll_area)
        self.scroll_area.setWidget(self.settings_panel)
        content_layout.addWidget(self.scroll_area, 1)
        main_layout.addWidget(self.content_container, 1)

        # Instantiate modular components
        self.analysis_preset_settings = AnalysisPresetSettings(self)
        self.engine_settings = EngineSettings(self.config_manager, self)
        self.full_analysis_settings = FullAnalysisSettings(self.config_manager, self)
        self.live_analysis_settings = LiveAnalysisSettings(self.config_manager, self)
        self.play_settings = PlaySettings(self.config_manager, self)
        self.book_settings = BookSettings(self.config_manager, self)
        self.api_settings = ApiSettings(self.config_manager, self)
        self.coach_settings = CoachSettings(self.config_manager, self)
        self.player_settings = PlayerSettings(self.config_manager, self)
        self.display_settings = DisplaySettings(self.config_manager, self)
        self.theme_accent_settings = ThemeAccentSettings(self.config_manager, self)
        self.board_pieces_settings = BoardPiecesSettings(self.config_manager, self)
        self.window_layout_settings = WindowLayoutSettings(self.config_manager, self)
        self.dashboard_layout_settings = DashboardLayoutSettings(
            self.config_manager, self
        )
        self.sound_settings = SoundSettings(self.config_manager, self)
        self.storage_settings = StorageSettings(self)
        self.retention_settings = RetentionSettings(self.config_manager, self)
        self.maintenance_settings = MaintenanceSettings(self)
        self.backup_settings = BackupSettings(self)
        self.danger_settings = DangerSettings(self)
        self.links_settings = LinksSettings(self)
        self.tour_settings = TourSettings(self)
        self.shortcut_settings = ShortcutSettings(self.config_manager, self)

        # Category pages. Existing cards are reused until the generic binder
        # migration lands, but the navigation and layout are now scalable.
        self._page_dividers: list[tuple[QFrame, QWidget]] = []
        self._page_ids = tuple(page_id for page_id, _label_fn in _PAGE_SPECS)
        self._page_label_by_id = {
            page_id: label_fn() for page_id, label_fn in _PAGE_SPECS
        }
        cards_by_id = {
            "analysis": [
                self.analysis_preset_settings,
                self.engine_settings,
                self.full_analysis_settings,
                self.live_analysis_settings,
                self.book_settings,
            ],
            "play_learn": [self.play_settings],
            "appearance": [
                self.display_settings,
                self.theme_accent_settings,
                self.window_layout_settings,
                self.dashboard_layout_settings,
            ],
            "board_sound": [
                self.board_pieces_settings,
                self.sound_settings,
            ],
            "ai_coach": [self.api_settings, self.coach_settings],
            "integrations": [self.player_settings],
            "data_storage": [
                self.storage_settings,
                self.retention_settings,
                self.maintenance_settings,
                self.backup_settings,
                self.danger_settings,
            ],
            "keyboard": [self.shortcut_settings],
            "about_links": [self.links_settings, self.tour_settings],
        }
        self._settings_pages = {
            self._page_label_by_id[page_id]: cards_by_id[page_id]
            for page_id in self._page_ids
        }
        for _category, cards in self._settings_pages.items():
            page = QWidget()
            page.setObjectName("SettingsPage")
            page.setStyleSheet("#SettingsPage { background: transparent; }")
            page_layout = QVBoxLayout(page)
            page_layout.setContentsMargins(0, 0, 0, 0)
            page_layout.setSpacing(18)
            for index, card in enumerate(cards):
                if index:
                    divider = self._section_divider()
                    self._page_dividers.append((divider, card))
                    page_layout.addWidget(divider)
                page_layout.addWidget(card)
            page_layout.addStretch(1)
            self.pages.addWidget(page)

        self._apply_settings_card_fonts()
        self._search_index = self._build_search_index()
        self._populate_categories()
        self.category_list.currentRowChanged.connect(self._on_category_row_changed)

        # Connections
        for card in (
            self.display_settings,
            self.theme_accent_settings,
            self.board_pieces_settings,
        ):
            card.theme_refreshed.connect(self.on_theme_refreshed)
        self.window_layout_settings.sidebar_prefs_changed.connect(
            self.sidebar_prefs_changed.emit
        )
        self.window_layout_settings.history_view_changed.connect(
            self.appearance_prefs_changed.emit
        )
        self.dashboard_layout_settings.order_changed.connect(
            self.appearance_prefs_changed.emit
        )
        self.analysis_preset_settings.preset_selected.connect(
            self._apply_analysis_preset
        )
        for card in (
            self.engine_settings,
            self.full_analysis_settings,
            self.live_analysis_settings,
        ):
            card.binder.changed.connect(self._on_analysis_binder_changed)
        self.play_settings.binder.changed.connect(self._on_play_binder_changed)
        for card in (
            self.storage_settings,
            self.retention_settings,
            self.maintenance_settings,
            self.backup_settings,
            self.danger_settings,
        ):
            card.data_changed.connect(self._on_storage_data_changed)

        # Backwards compatibility aliases for tests
        self.path_input = self.engine_settings.path_input
        self.depth_combo = self.full_analysis_settings.depth_combo
        self.time_cap_combo = self.full_analysis_settings.time_cap_combo
        self.multi_pv_input = self.full_analysis_settings.multi_pv_input
        self.use_cache_checkbox = self.full_analysis_settings.cache_checkbox
        self.live_time_input = self.live_analysis_settings.live_time_input
        self.live_multi_pv_input = self.live_analysis_settings.live_multi_pv_input
        self.engine_lines_checkbox = self.live_analysis_settings.engine_lines_checkbox
        self.threads_input = self.engine_settings.threads_input
        self.hash_input = self.engine_settings.hash_input

        self.llm_profile_combo = self.api_settings.llm_profile_combo
        self.llm_provider_combo = self.api_settings.llm_provider_combo
        self.llm_profile_name = self.api_settings.llm_profile_name
        self.llm_key_input = self.api_settings.llm_key_input
        self.llm_model_input = self.api_settings.llm_model_input
        self.llm_url_input = self.api_settings.llm_url_input
        self.lichess_token_input = self.player_settings.lichess_token_input
        self.llm_test_btn = self.api_settings.llm_test_btn
        self.llm_test_result = self.api_settings.llm_test_result
        self.explain_trivial_checkbox = self.coach_settings.explain_trivial_checkbox
        self.explain_ttl_combo = self.retention_settings.explain_ttl_combo
        self.clear_explanations_btn = (
            self.maintenance_settings.clear_explanations_btn
        )

        self.chesscom_input = self.player_settings.chesscom_input
        self.lichess_input = self.player_settings.lichess_input
        self.games_limit_input = self.player_settings.games_limit_input

        self.theme_combo = None
        self.piece_combo = None
        self.sound_checkbox = self.sound_settings.sound_checkbox
        self.sound_volume_input = self.sound_settings.volume_input
        self.app_language_combo = self.display_settings.app_language_combo
        self.coordinates_checkbox = self.board_pieces_settings.coordinates_checkbox
        self.classification_checkbox = self.board_pieces_settings.classification_checkbox
        self.best_move_arrow_checkbox = (
            self.board_pieces_settings.best_move_arrow_checkbox
        )
        self.last_move_checkbox = self.board_pieces_settings.last_move_checkbox
        self.eval_bar_checkbox = self.board_pieces_settings.eval_bar_checkbox
        self.remember_window_checkbox = (
            self.window_layout_settings.remember_window_checkbox
        )
        self.color_btn = self.theme_accent_settings.custom_accent_btn

        self.clear_cache_btn = self.maintenance_settings.clear_cache_btn
        self.clear_data_btn = self.danger_settings.clear_data_btn

        self.website_btn = self.links_settings.website_btn
        self.feedback_btn = self.links_settings.feedback_btn
        self.update_btn = self.links_settings.update_btn

        # Engine values last applied to the running analyzer. Binder-driven
        # cards persist on edit, so Save compares against what the engine
        # actually uses instead of "config vs widget".
        self._applied_engine_path = self.config_manager.engine_path
        self._applied_engine_threads = self.config_manager.engine_threads
        self._applied_engine_hash = self.config_manager.engine_hash
        self.analysis_preset_settings.set_preset(self.config_manager.analysis_preset)

        self._apply_mode()

    def reload_from_config(self):
        self.config_manager.reload_config()
        self.analysis_preset_settings.set_preset(
            self.config_manager.analysis_preset
        )
        self.engine_settings.reload_from_config()
        self.full_analysis_settings.reload_from_config()
        self.live_analysis_settings.reload_from_config()
        self.play_settings.reload_from_config()
        self.book_settings.reload_from_config()
        self.player_settings.reload_from_config()
        self.display_settings.reload_from_config()
        self.theme_accent_settings.reload_from_config()
        self.board_pieces_settings.reload_from_config()
        self.window_layout_settings.reload_from_config()
        self.dashboard_layout_settings.reload_from_config()
        self.sound_settings.reload_from_config()
        self.api_settings._reload_profile_combo()
        self.coach_settings.sync_explanation_settings()
        self.api_settings._update_active_label()
        self.shortcut_settings.reload_from_config()
        self.retention_settings.reload_from_config()
        self.storage_settings.refresh_stats()

    def _apply_settings_card_fonts(self) -> None:
        """Give every settings card the same title weight and size.

        Setting the font on the QGroupBox does not leak into role-styled
        labels, unlike a QSS font-size rule on the group box.
        """
        title_font = self.font()
        title_font.setPixelSize(ThemeManager.scaled_px(20))
        title_font.setWeight(QFont.Weight.Bold)
        for card in self.findChildren(QGroupBox):
            if card.property("settingsCard"):
                card.setFont(title_font)

    @staticmethod
    def _section_divider() -> QFrame:
        """Single separator between cards, so every page divides groups the same way."""
        divider = QFrame()
        divider.setObjectName("SettingsDivider")
        divider.setFrameShape(QFrame.Shape.HLine)
        return divider

    def _apply_rail_width(self, *_args) -> None:
        """Scale the category rail with text zoom so labels stay readable."""
        if hasattr(self, "category_rail"):
            self.category_rail.setFixedWidth(ThemeManager.scaled_px(220))

    def _sync_section_dividers(self) -> None:
        """Hide a divider when the card it introduces is hidden (Basic mode)."""
        for divider, card in self._page_dividers:
            divider.setVisible(not card.isHidden())

    def _on_analysis_binder_changed(self, key, _value) -> None:
        """Mark a preset custom and mirror panel shortcuts."""
        if (
            key in MANAGED_KEYS
            and not self._applying_analysis_preset
            and self.config_manager.analysis_preset != "custom"
        ):
            self.config_manager.set("analysis_preset", "custom")
            self.analysis_preset_settings.set_preset("custom")
        if key in {"use_cache", "engine_lines_enabled"}:
            self.analysis_prefs_changed.emit()

    def _on_play_binder_changed(self, key, _value) -> None:
        """Invalidate Stats when engine-game inclusion changes."""
        if key == "play_include_in_stats":
            self.play_prefs_changed.emit()

    def _apply_analysis_preset(self, key: str) -> None:
        """Apply all managed settings for a preset in one save."""
        if key not in PRESET_KEYS:
            return
        values = resolve_preset(key)
        self._applying_analysis_preset = True
        try:
            self.config_manager.set_many({**values, "analysis_preset": key})
            self.engine_settings.binder.load()
            self.full_analysis_settings.binder.load()
            self.live_analysis_settings.binder.load()
            self._applied_engine_threads = self.config_manager.engine_threads
            self._applied_engine_hash = self.config_manager.engine_hash
            self.analysis_preset_settings.set_preset(key)
        finally:
            self._applying_analysis_preset = False

        self.engine_settings_changed.emit()
        self.analysis_prefs_changed.emit()

    def _on_storage_data_changed(self) -> None:
        """Re-read usage numbers after any storage card mutates local data."""
        self.storage_settings.refresh_stats()

    def sync_analysis_shortcuts(self) -> None:
        """Reload analysis cards after the eval panel changed the same keys."""
        self.full_analysis_settings.binder.load()
        self.live_analysis_settings.binder.load()

    def _build_search_index(self) -> dict[int, str]:
        """Searchable keywords per category in the active locale."""
        page_index_by_id = {
            page_id: idx for idx, page_id in enumerate(self._page_ids)
        }
        index: dict[int, str] = {}
        page_cards = list(self._settings_pages.values())
        for page_index, page_id in enumerate(self._page_ids):
            category_title = self._page_label_by_id[page_id]
            extras_fn = _PAGE_SEARCH_EXTRAS.get(page_id)
            parts = [category_title, extras_fn() if extras_fn is not None else ""]
            for card in page_cards[page_index]:
                if self._mode == "basic" and card.isHidden():
                    continue
                if isinstance(card, QGroupBox) and card.title():
                    parts.append(card.title())
                for lbl in card.findChildren(QLabel):
                    if self._mode == "basic" and lbl.isHidden():
                        continue
                    text = lbl.text()
                    if text:
                        parts.append(text)
            index[page_index] = " ".join(parts).lower()

        for spec in SETTINGS:
            if not spec.ui or spec.tier == "internal":
                continue
            if self._mode == "basic" and spec.tier != "basic":
                continue
            page_id = _CATEGORY_TO_PAGE_ID.get(spec.category)
            if page_id is None or page_id not in page_index_by_id:
                continue
            page_index = page_index_by_id[page_id]
            choice_terms = [tr(choice.label) for choice in spec.choices]
            index[page_index] += " " + " ".join(
                [
                    spec.key,
                    tr(spec.label),
                    tr(spec.description),
                    *choice_terms,
                    str(spec.default),
                ]
            ).lower()
        return index

    def _populate_categories(self, query: str = "") -> None:
        self.category_list.blockSignals(True)
        self.category_list.clear()
        query = query.strip().lower()
        visible = [
            (any(not card.isHidden() for card in cards) if cards else True)
            for cards in self._settings_pages.values()
        ]

        if not query:
            for index, (category, _cards) in enumerate(self._settings_pages.items()):
                if not visible[index]:
                    continue
                item = QListWidgetItem(category)
                item.setData(Qt.ItemDataRole.UserRole, index)
                self.category_list.addItem(item)
        else:
            for index, category in enumerate(self._settings_pages):
                if not visible[index]:
                    continue
                if query in self._search_index.get(index, ""):
                    item = QListWidgetItem(category)
                    item.setData(Qt.ItemDataRole.UserRole, index)
                    self.category_list.addItem(item)
            if self.category_list.count() == 0:
                item = QListWidgetItem(tr("settings.view.no_search_results"))
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                self.category_list.addItem(item)

        self.category_list.blockSignals(False)
        if self.category_list.count():
            self.category_list.setCurrentRow(0)
            self._on_category_row_changed(0)

    def _on_category_row_changed(self, row: int) -> None:
        item = self.category_list.item(row)
        if item is None:
            return
        page_index = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(page_index, int):
            self.pages.setCurrentIndex(page_index)
            self._flush_stale_style_cards()

    def select_category(self, category: str, card: QWidget | None = None) -> bool:
        """Select a Settings category by ID/name and ensure ``card`` is visible."""
        if self.search_input.text().strip():
            self.search_input.clear()
        page_id = _CATEGORY_TO_PAGE_ID.get(category)
        target_label = self._page_label_by_id.get(page_id, category) if page_id else category
        for row in range(self.category_list.count()):
            item = self.category_list.item(row)
            if item is not None and item.text() == target_label:
                self.category_list.setCurrentRow(row)
                self._on_category_row_changed(row)
                self._sync_page_height()
                if card is not None and hasattr(self, "scroll_area"):
                    self.scroll_area.ensureWidgetVisible(card, 16, 16)
                return True
        return False

    def _sync_page_height(self, _index: int = -1) -> None:
        """Re-measure the panel so the scroll range matches the visible page."""
        if not hasattr(self, "settings_panel"):
            return
        self.pages.updateGeometry()
        layout = self.settings_panel.layout()
        if layout is not None:
            # The panel's cached hint still reflects the previous page until the
            # layout is invalidated and re-activated.
            layout.invalidate()
            layout.activate()
        viewport_height = self.scroll_area.viewport().height()
        target = max(viewport_height, self.settings_panel.sizeHint().height())
        if self.settings_panel.height() != target:
            self.settings_panel.resize(self.settings_panel.width(), target)

    def resizeEvent(self, event):  # noqa: N802 - Qt override
        super().resizeEvent(event)
        # Coalesce rapid window-drag resize frames before re-measuring height.
        self._sync_height_timer.start()

    def _filter_categories(self, text: str) -> None:
        self._populate_categories(text)
        query = text.strip()
        if query:
            QTimer.singleShot(0, lambda q=query: self._scroll_to_query(q))
        else:
            QTimer.singleShot(0, self._scroll_to_top)

    def _scroll_to_top(self) -> None:
        if hasattr(self, "scroll_area"):
            self.scroll_area.verticalScrollBar().setValue(0)

    def _scroll_to_query(self, query: str) -> None:
        """Scroll the options panel to the first card matching the search."""
        if not query or not hasattr(self, "scroll_area"):
            return
        categories = list(self._settings_pages)
        page_index = self.pages.currentIndex()
        if not 0 <= page_index < len(categories):
            return

        candidates = []
        for root in self._settings_pages[categories[page_index]]:
            candidates.append(root)
            candidates.extend(root.findChildren(QGroupBox))

        needle = query.lower()
        for card in candidates:
            if card.isHidden():
                continue
            texts = [card.title()] if isinstance(card, QGroupBox) else []
            texts.extend(label.text() for label in card.findChildren(QLabel))
            if any(needle in text.lower() for text in texts if text):
                offset = card.mapTo(self.settings_panel, QPoint(0, 0)).y()
                self.scroll_area.verticalScrollBar().setValue(max(0, offset - 16))
                return
        self._scroll_to_top()

    def _refresh_category_visibility(self) -> None:
        if self.search_input.text().strip():
            return
        current_page = self.pages.currentIndex()
        self._populate_categories()
        for row in range(self.category_list.count()):
            item = self.category_list.item(row)
            if item and item.data(Qt.ItemDataRole.UserRole) == current_page:
                self.category_list.setCurrentRow(row)
                return

    def _create_save_button(self):
        btn = Button(
            tr("settings.view.save"),
            ButtonVariant.PRIMARY,
            icon="save",
            tooltip=tr("settings.view.save_tooltip"),
            on_click=self.save_all_settings,
        )
        return btn

    def on_theme_refreshed(self):
        window = self.window()
        if hasattr(window, "refresh_theme"):
            window.refresh_theme()

    def _create_mode_toggle(self):
        btn = Button(variant=ButtonVariant.FILLED, on_click=self._toggle_mode)
        self._update_mode_toggle_text(btn)
        return btn

    def _update_mode_toggle_text(self, btn=None):
        b = btn or self.mode_toggle_btn
        b.setText(
            tr("settings.view.mode_advanced")
            if self._mode == "basic"
            else tr("settings.view.mode_basic")
        )
        icon_name = "cog" if self._mode == "basic" else "chevron-left"
        b.set_icon_spec(icon_name)
        b.setToolTip(
            tr("settings.view.mode_advanced_tooltip")
            if self._mode == "basic"
            else tr("settings.view.mode_basic_tooltip")
        )

    def _toggle_mode(self):
        self._mode = "advanced" if self._mode == "basic" else "basic"
        self._apply_mode()
        self._update_mode_toggle_text()
        self.config_manager.config["settings_mode"] = self._mode
        self.config_manager.save_config()

    def _apply_mode(self):
        is_advanced = self._mode == "advanced"

        self.engine_settings.set_advanced_visible(is_advanced)
        self.full_analysis_settings.set_advanced_visible(is_advanced)
        self.live_analysis_settings.set_advanced_visible(is_advanced)
        self.play_settings.set_advanced_visible(is_advanced)
        self.book_settings.set_advanced_visible(is_advanced)
        self.api_settings.set_advanced_visible(is_advanced)
        self.coach_settings.set_advanced_visible(is_advanced)
        self.player_settings.set_advanced_visible(is_advanced)
        self.display_settings.set_advanced_visible(is_advanced)
        self.theme_accent_settings.set_advanced_visible(is_advanced)
        self.board_pieces_settings.set_advanced_visible(is_advanced)
        self.window_layout_settings.set_advanced_visible(is_advanced)
        self.dashboard_layout_settings.set_advanced_visible(is_advanced)
        self.sound_settings.set_advanced_visible(is_advanced)
        self.storage_settings.set_advanced_visible(is_advanced)
        self.retention_settings.set_advanced_visible(is_advanced)
        self.maintenance_settings.set_advanced_visible(is_advanced)
        self.backup_settings.set_advanced_visible(is_advanced)
        self.danger_settings.set_advanced_visible(is_advanced)
        self.links_settings.set_advanced_visible(is_advanced)
        self.tour_settings.set_advanced_visible(is_advanced)
        self.shortcut_settings.set_advanced_visible(is_advanced)
        self._sync_section_dividers()
        self._search_index = self._build_search_index()
        self._refresh_category_visibility()

    def save_all_settings(self):
        """Flush every settings card, validate the engine, and notify consumers."""
        path = self.engine_settings.path_input.text().strip()
        if not path:
            ToastManager.warning(self, tr("settings.view.toast_invalid_engine"))
            return

        threads, threads_ok = self.engine_settings._validated_threads()
        hash_mb, hash_ok = self.engine_settings._validated_hash()

        if not threads_ok or not hash_ok:
            return

        # Persist the profile editor without changing the active profile unless
        # the active profile itself was renamed.
        if not self.api_settings._persist_current_profile():
            return

        # Resolve the token-dependent games cap before flushing so the user
        # still sees the warning when the requested value was too high.
        warning_msg = self.player_settings.apply_games_limit(
            self.player_settings.games_limit_input.text().strip()
        )

        # Persist anything the binder cards have not auto-saved yet.
        self._flush_binders()

        # Save to disk
        self.config_manager.save_config()

        # Emit signals for UI and engine updates
        from src.utils.logger import logger
        path_changed = self._applied_engine_path != path
        threads_changed = self._applied_engine_threads != threads
        hash_changed = self._applied_engine_hash != hash_mb

        if path_changed:
            logger.info(f"SettingsView: Engine path changed to {path}")
            self.engine_path_changed.emit(path)
            self._applied_engine_path = path
        if threads_changed or hash_changed:
            logger.info(f"SettingsView: Engine settings changed. Threads={threads} (changed: {threads_changed}), Hash={hash_mb} (changed: {hash_changed})")
            self.engine_settings_changed.emit()
            self._applied_engine_threads = threads
            self._applied_engine_hash = hash_mb
        else:
            logger.info("SettingsView: Engine settings (Threads, Hash) were NOT modified during this save.")

        self.llm_config_changed.emit()
        self.usernames_changed.emit()

        self.engine_settings.validate_engine_path()
        self.book_settings.validate_polyglot_path()
        self.api_settings._reload_profile_combo()

        if warning_msg:
            ToastManager.warning(
                self, tr("settings.view.toast_saved_warning", warning=warning_msg)
            )
        else:
            ToastManager.success(self, tr("settings.view.toast_saved"))

    def _flush_binders(self) -> None:
        """Persist widget state for every card that uses a SettingsBinder."""
        binder_cards = (
            (self.engine_settings, "binder"),
            (self.full_analysis_settings, "binder"),
            (self.live_analysis_settings, "binder"),
            (self.play_settings, "binder"),
            (self.display_settings, "binder"),
            (self.theme_accent_settings, "binder"),
            (self.board_pieces_settings, "binder"),
            (self.window_layout_settings, "binder"),
            (self.sound_settings, "binder"),
            (self.shortcut_settings, "binder"),
            (self.coach_settings, "binder"),
            (self.retention_settings, "binder"),
        )
        for card, attr in binder_cards:
            binder = getattr(card, attr, None)
            if binder is not None:
                binder.commit_all()

        # The Integrations page is a composite of three cards, each with its
        # own binder, so it cannot be expressed as a single (card, "binder").
        self.player_settings.commit_all()

    def save_usernames(self):
        # Resolve the requested cap before flushing: the binder commit writes
        # the already-clamped value back to the slider, which would hide the
        # warning. The token provider reads the just-typed field directly.
        warning_msg = self.player_settings.apply_games_limit(
            self.games_limit_input.text().strip()
        )
        self.player_settings.commit_all()
        self.config_manager.set("chesscom_username", self.chesscom_input.text().strip())
        self.config_manager.set("lichess_username", self.lichess_input.text().strip())
        self.usernames_changed.emit()

        if warning_msg:
            ToastManager.warning(
                self, tr("settings.view.toast_saved_warning", warning=warning_msg)
            )
        else:
            ToastManager.success(self, tr("settings.view.toast_saved"))

    def refresh_styles(self):
        """Refresh the few state-dependent bits; chrome is global QSS.

        Cards keep their own hooks until every child control is migrated
        (tabs, profile preview, board swatches are still in progress).
        """
        self._apply_settings_card_fonts()
        if hasattr(self, 'mode_toggle_btn') and self.mode_toggle_btn:
            self._update_mode_toggle_text(self.mode_toggle_btn)

        cards = (
            getattr(self, 'analysis_preset_settings', None),
            getattr(self, 'engine_settings', None),
            getattr(self, 'full_analysis_settings', None),
            getattr(self, 'live_analysis_settings', None),
            getattr(self, 'play_settings', None),
            getattr(self, 'book_settings', None),
            getattr(self, 'api_settings', None),
            getattr(self, 'coach_settings', None),
            getattr(self, 'player_settings', None),
            getattr(self, 'display_settings', None),
            getattr(self, 'theme_accent_settings', None),
            getattr(self, 'board_pieces_settings', None),
            getattr(self, 'window_layout_settings', None),
            getattr(self, 'dashboard_layout_settings', None),
            getattr(self, 'sound_settings', None),
            getattr(self, 'storage_settings', None),
            getattr(self, 'retention_settings', None),
            getattr(self, 'maintenance_settings', None),
            getattr(self, 'backup_settings', None),
            getattr(self, 'danger_settings', None),
            getattr(self, 'links_settings', None),
            getattr(self, 'tour_settings', None),
            getattr(self, 'shortcut_settings', None),
        )
        stale_cards = getattr(self, "_stale_style_cards", None)
        if stale_cards is None:
            stale_cards = set()
            self._stale_style_cards = stale_cards
        for card in cards:
            if not card or not hasattr(card, "refresh_styles"):
                continue
            if self.isVisible() and card.isVisible():
                card.refresh_styles()
                stale_cards.discard(card)
            else:
                stale_cards.add(card)

    def _flush_stale_style_cards(self) -> None:
        stale_cards = getattr(self, "_stale_style_cards", None)
        if not stale_cards:
            return
        for card in list(stale_cards):
            if card.isVisible():
                card.refresh_styles()
                stale_cards.discard(card)
