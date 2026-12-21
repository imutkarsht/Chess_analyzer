import datetime

from PyQt6.QtCore import QDate, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.backend.api.import_limits import clamp_games_limit, current_token
from src.backend.cache.api_cache import ApiGameCache
from src.backend.models.game_info import GameInfo
from src.backend.storage.game_history import GameHistoryManager
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    DatePicker,
    FlowLayout,
    FormField,
    IconLabel,
    Input,
    InputSize,
    Label,
    PulsingSkeleton,
    Tabs,
    TabVariant,
    TextRole,
    TextTone,
    ToastManager,
)
from src.gui.import_workspace import GameBatch
from src.gui.theme import ThemeManager
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.i18n import tr, trn
from src.utils.config import ConfigManager
from src.workers.imports import ApiWorker


class SegmentedSelector(QWidget):
    """Segmented source/mode control backed by the shared Tabs component."""

    valueChanged = pyqtSignal(str)

    def __init__(self, options: list[tuple], initial_key: str = None, parent=None):
        super().__init__(parent)
        self._keys = [opt[0] for opt in options]
        self._updating = False
        self.selected_key = initial_key or self._keys[0]

        self.tabs = Tabs(
            TabVariant.SEGMENTED,
            active_style="accent",
            expand=False,
            track_padding=2,
            spacing=2,
            padding=(4, 14, 4, 14),
            radius=6,
            font_size=13,
            icon_size=16,
        )
        for opt in options:
            label = opt[1]
            icon = self._icon_spec(opt[2]) if len(opt) > 2 else None
            self.tabs.add_tab(label, icon=icon)
        self.tabs.current_changed.connect(self._on_tab_changed)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tabs)

        self.tabs.set_current_index(self._keys.index(self.selected_key))

    @staticmethod
    def _icon_spec(icon_name: str):
        """The shared resolver accepts asset paths and themed icon names."""
        return icon_name

    def _on_tab_changed(self, index: int) -> None:
        if not 0 <= index < len(self._keys):
            return
        self.selected_key = self._keys[index]
        if not self._updating:
            self.valueChanged.emit(self.selected_key)

    def value(self) -> str:
        return self.selected_key

    def setValue(self, key: str):
        if key not in self._keys:
            return
        self._updating = True
        try:
            self.selected_key = key
            self.tabs.set_current_index(self._keys.index(key))
        finally:
            self._updating = False

    def refresh_styles(self):
        self.tabs.refresh_styles()


def fetch_job(cache: ApiGameCache, mode: str, platform: str, username: str, date: datetime.date, game_id: str, limit: int) -> list[GameInfo]:
    if mode == "recent":
        if platform == "lichess":
            from src.backend.api.lichess_api import LichessAPI

            def func_recent_li():
                return LichessAPI().get_user_games(username, limit)
            func = func_recent_li
        else:
            from src.backend.api.chess_com_api import ChessComAPI

            def func_recent_cc():
                return ChessComAPI.get_last_games(username, limit)
            func = func_recent_cc
        return cache.get_recent(platform, username, limit, func)

    if mode == "date":
        if platform == "lichess":
            from src.backend.api.lichess_api import LichessAPI

            def func_date_li():
                return LichessAPI().get_user_games_by_date(username, date)
            func = func_date_li
        else:
            from src.backend.api.chess_com_api import ChessComAPI

            def func_date_cc():
                return ChessComAPI.get_user_games_by_date(username, date)
            func = func_date_cc
        return cache.get_by_date(platform, username, date, func)

    if mode == "url":
        if platform == "lichess":
            from src.backend.api.lichess_api import LichessAPI

            def func_url_li():
                return LichessAPI().get_game_by_id(game_id)
            func = func_url_li
        else:
            from src.backend.api.chess_com_api import ChessComAPI

            def func_url_cc():
                return ChessComAPI.get_game_by_id(game_id, username)
            func = func_url_cc
        result = cache.get_by_id(platform, game_id, func)
        return [result] if result else []
    return []


_STATE_FORM = 0
_STATE_LOADING = 1
_STATE_ERROR = 2
_STATE_EMPTY = 3


class OnlineFetchPanel(QWidget):
    batch_ready = pyqtSignal(object)
    navigate_to_settings = pyqtSignal()
    fetch_validation_failed = pyqtSignal(str)
    fetch_empty = pyqtSignal()
    fetch_failed = pyqtSignal(str)
    form_restored = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config_manager = ConfigManager()
        self.history_manager = GameHistoryManager()
        self.cache = ApiGameCache(self.history_manager)
        self._worker: ApiWorker | None = None
        self._last_query: dict = {}
        self._setup_ui()

        manager = ThemeManager.instance()
        manager.theme_changed.connect(self._on_theme_changed)
        manager.accent_changed.connect(self._on_theme_changed)

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------
    def _setup_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 20, 24, 20)
        root.setSpacing(20)

        self.controls_widget = QWidget()
        controls = QVBoxLayout(self.controls_widget)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(16)

        # Source / mode toolbar — no form labels.
        self.platform_selector = SegmentedSelector(
            [
                ("chesscom", tr("settings.integrations.platform.chesscom"), "assets/icons/chesscom.png"),
                ("lichess", tr("settings.integrations.platform.lichess"), "assets/icons/lichess.png"),
            ],
            "chesscom",
        )
        self.mode_selector = SegmentedSelector(
            [
                ("recent", tr("dialog.load_game.mode.recent"), "history"),
                ("date", tr("dialog.load_game.mode.date"), "calendar-alt"),
                ("url", tr("dialog.load_game.mode.url"), "link"),
            ],
            "recent",
        )
        self.platform_selector.valueChanged.connect(self._on_platform_changed)
        self.mode_selector.valueChanged.connect(self._on_mode_changed)
        for selector in (self.platform_selector, self.mode_selector):
            selector.setSizePolicy(
                QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed
            )

        self.toolbar_host = QWidget(self.controls_widget)
        toolbar_policy = QSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        toolbar_policy.setHeightForWidth(True)
        self.toolbar_host.setSizePolicy(toolbar_policy)
        self.toolbar_layout = FlowLayout(
            self.toolbar_host,
            horizontal_spacing=12,
            vertical_spacing=8,
        )
        self.toolbar_layout.addWidget(self.platform_selector)
        self.toolbar_layout.addWidget(self.mode_selector)
        controls.addWidget(self.toolbar_host)

        # Form card, capped and centered; scales with the UI text zoom.
        self.form_card = Card(
            variant=CardVariant.DEFAULT,
            size=CardSize.MD,
            padding=20,
            spacing=16,
            radius=12,
            width=ThemeManager.scaled_px(520),
            object_name="FetchCard",
        )
        card = self.form_card.body_layout
        card.setSpacing(16)

        self.username_input = Input(
            placeholder=tr("dialog.load_game.username_label"),
            size=InputSize.LG,
            on_submit=self._fetch,
        )
        self.username_field = FormField(
            tr("dialog.load_game.username_label"), self.username_input
        )
        card.addWidget(self.username_field)

        self.date_picker = DatePicker(
            self,
            label="",
            initial_date=QDate.currentDate(),
            maximum=QDate.currentDate(),
            compact=True,
        )
        self.date_field = FormField(
            tr("dialog.load_game.date_label"),
            self.date_picker,
            tr("dialog.load_game.date_hint"),
        )
        card.addWidget(self.date_field)

        self.url_input = Input(
            placeholder="https://www.chess.com/game/…",
            size=InputSize.LG,
            on_submit=self._fetch,
        )
        self.url_field = FormField(
            tr("dialog.load_game.url_label"),
            self.url_input,
            tr("dialog.load_game.url_hint"),
        )
        card.addWidget(self.url_field)

        self.fetch_btn = Button(
            tr("dialog.load_game.fetch_games_btn"),
            ButtonVariant.PRIMARY,
            ButtonSize.MD,
            icon="cloud-download-alt",
            full_width=True,
            tooltip=tr("dialog.load_game.fetch_games_tooltip"),
            on_click=self._fetch,
        )
        self.fetch_btn.setMinimumHeight(40)
        self.cancel_btn = Button(
            tr("action.cancel"),
            ButtonVariant.GHOST,
            ButtonSize.MD,
            tooltip=tr("dialog.load_game.cancel_fetch_tooltip"),
            on_click=self._cancel_fetch,
        )
        self.cancel_btn.setVisible(False)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 4, 0, 0)
        actions.setSpacing(8)
        actions.addWidget(self.fetch_btn, 1)
        actions.addWidget(self.cancel_btn)
        card.addLayout(actions)

        card_row = QHBoxLayout()
        card_row.setContentsMargins(0, 0, 0, 0)
        card_row.addStretch(1)
        card_row.addWidget(self.form_card)
        card_row.addStretch(1)
        controls.addLayout(card_row)
        controls.addStretch(1)

        # One page at a time: form, loading, error, or empty.
        self.state_stack = QStackedWidget()
        self.state_stack.addWidget(self.controls_widget)
        self.state_stack.addWidget(self._build_loading_state())
        self.state_stack.addWidget(self._build_error_state())
        self.state_stack.addWidget(self._build_empty_state())
        self.state_stack.setCurrentIndex(_STATE_FORM)
        root.addWidget(self.state_stack, 1)

        self._on_platform_changed("chesscom")
        self._on_mode_changed("recent")
        self.refresh_styles()

    def _build_loading_state(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        self._skeleton = PulsingSkeleton(
            tr("dialog.load_game.fetching"), " ", sections=()
        )
        layout.addWidget(self._skeleton)
        layout.addStretch(1)
        return page

    def _build_error_state(self) -> QWidget:
        page = QFrame()
        page.setObjectName("InlineState")
        self._error_page = page
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(8)

        self._error_icon = IconLabel(
            size=28,
            tone=TextTone.BLUNDER,
            fallback="!",
        )
        layout.addWidget(self._error_icon, 0, Qt.AlignmentFlag.AlignHCenter)

        self._error_title = Label(
            tr("dialog.load_game.error_title"),
            role=TextRole.BODY_LARGE,
            weight=600,
        )
        self._error_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._error_message = Label(
            "",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        self._error_message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        retry = Button(
            tr("dialog.load_game.try_again"),
            ButtonVariant.TONAL,
            ButtonSize.SM,
            tooltip=tr("dialog.load_game.retry_tooltip"),
            on_click=self._fetch,
        )
        retry.setMaximumWidth(120)

        layout.addStretch(1)
        layout.addWidget(self._error_title)
        layout.addWidget(self._error_message)
        layout.addWidget(retry, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addStretch(1)
        return page

    def _build_empty_state(self) -> QWidget:
        page = QFrame()
        page.setObjectName("InlineState")
        self._empty_page = page
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(8)

        self._empty_icon = IconLabel(
            size=28,
            tone=TextTone.MUTED,
            fallback="?",
        )

        title = Label(tr("dialog.load_game.empty_title"), role=TextRole.SUBHEADING)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title = title
        description = Label(
            tr("dialog.load_game.empty_description"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_description = description

        actions = QHBoxLayout()
        actions.setSpacing(8)
        actions.addStretch(1)
        change = Button(
            tr("dialog.load_game.change_filters_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("dialog.load_game.change_filters_tooltip"),
            on_click=self._show_filters,
        )
        settings = Button(
            tr("dialog.load_game.open_settings_btn"),
            ButtonVariant.LINK,
            ButtonSize.SM,
            tooltip=tr("dialog.load_game.open_settings_tooltip"),
            on_click=self.navigate_to_settings.emit,
        )
        actions.addWidget(change)
        actions.addWidget(settings)
        actions.addStretch(1)

        layout.addStretch(1)
        layout.addWidget(self._empty_icon, 0, Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(6)
        layout.addLayout(actions)
        layout.addStretch(1)
        return page

    def _on_theme_changed(self, *_args) -> None:
        self.refresh_styles()

    def refresh_styles(self) -> None:
        """Chrome and label typography are global; re-tint the state icons."""
        self._error_icon.set_icon("exclamation-circle")
        self._empty_icon.set_icon("search")
        if hasattr(self, "form_card"):
            self.form_card.setFixedWidth(ThemeManager.scaled_px(520))
            self.form_card.updateGeometry()
            self.controls_widget.updateGeometry()

    # ------------------------------------------------------------------
    # Form state
    # ------------------------------------------------------------------
    def _on_platform_changed(self, platform: str) -> None:
        username = (
            self.config_manager.chesscom_username
            if platform == "chesscom"
            else self.config_manager.lichess_username
        )
        self.username_input.setText(username)
        self._update_fields_visibility()

    def _on_mode_changed(self, mode: str) -> None:
        self._update_fields_visibility()

    def _update_fields_visibility(self) -> None:
        platform = self.platform_selector.value()
        mode = self.mode_selector.value()

        recent_mode = mode == "recent"
        date_mode = mode == "date"
        url_mode = mode == "url"

        # Chess.com has no game-id endpoint, so URL imports search the
        # player's public archive and need the username.
        show_username = recent_mode or date_mode or (
            url_mode and platform == "chesscom"
        )
        self.username_field.setVisible(show_username)
        self.date_field.setVisible(date_mode)
        self.url_field.setVisible(url_mode)

        if url_mode:
            self.url_input.setPlaceholderText(
                "https://lichess.org/…"
                if platform == "lichess"
                else "https://www.chess.com/game/…"
            )
            self.fetch_btn.setText(tr("dialog.load_game.fetch_game_btn"))
        else:
            self.fetch_btn.setText(tr("dialog.load_game.fetch_games_btn"))
        self._refresh_username_hint()

    def _refresh_username_hint(self) -> None:
        mode = self.mode_selector.value()
        platform = self.platform_selector.value()
        if mode == "recent":
            limit = clamp_games_limit(
                self.config_manager.api_games_limit,
                current_token(self.config_manager),
            )
            platform_name = (
                tr("settings.integrations.platform.chesscom")
                if platform == "chesscom"
                else tr("settings.integrations.platform.lichess")
            )
            self.username_field.set_description(
                trn(
                    "dialog.load_game.recent_hint",
                    limit,
                    limit=limit,
                    platform=platform_name,
                )
            )
        elif mode == "date":
            self.username_field.set_description(
                tr("dialog.load_game.date_username_hint")
            )
        elif platform == "chesscom":
            self.username_field.set_description(
                tr("dialog.load_game.url_chesscom_hint")
            )
        else:
            self.username_field.set_description(
                tr("dialog.load_game.url_lichess_hint")
            )

    def _show_filters(self) -> None:
        self._show_state(_STATE_FORM)
        self.form_restored.emit()

    def _show_state(self, index: int) -> None:
        self.state_stack.setCurrentIndex(index)

    # ------------------------------------------------------------------
    # Fetching
    # ------------------------------------------------------------------
    def _fetch(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return

        platform = self.platform_selector.value()
        mode = self.mode_selector.value()
        username = self.username_input.text().strip()
        url = self.url_input.text().strip()
        qdate = self.date_picker.date()

        if mode == "date" and (qdate is None or not qdate.isValid()):
            ToastManager.warning(self, tr("dialog.load_game.pick_date"))
            return
        date = (
            datetime.date(qdate.year(), qdate.month(), qdate.day())
            if qdate is not None and qdate.isValid()
            else datetime.date.today()
        )

        username_required = mode in ("recent", "date")
        if username_required and not username:
            ToastManager.warning(self, tr("dialog.load_game.enter_username"))
            self.username_input.setFocus()
            self.fetch_validation_failed.emit("empty_username")
            return

        game_id = ""
        if mode == "url":
            if not url:
                ToastManager.warning(self, tr("dialog.load_game.paste_url"))
                self.url_input.setFocus()
                return
            detected = self._platform_for_url(url)
            if detected is None:
                ToastManager.error(
                    self, tr("dialog.load_game.invalid_url")
                )
                return
            if detected != platform:
                typed_username = username
                self.platform_selector.setValue(detected)
                self._on_platform_changed(detected)
                if typed_username:
                    self.username_input.setText(typed_username)
                platform = detected
                username = self.username_input.text().strip()

            if platform == "lichess":
                from src.backend.api.lichess_api import LichessAPI

                game_id = LichessAPI().extract_game_id(url)
            else:
                from src.backend.api.chess_com_api import ChessComAPI

                game_id = ChessComAPI.extract_game_id(url)

            if not game_id:
                ToastManager.error(self, tr("dialog.load_game.invalid_game_id"))
                return

            if platform == "chesscom" and not username:
                ToastManager.warning(
                    self,
                    tr("dialog.load_game.chesscom_archive_username"),
                )
                self.username_input.setFocus()
                return

        self._last_query = {
            "platform": platform,
            "mode": mode,
            "username": username,
            "date": date,
            "url": url,
        }

        self._set_busy(True)
        self._skeleton._subtitle.setText(self._query_summary())
        self._skeleton.start()
        self._show_state(_STATE_LOADING)

        limit = clamp_games_limit(
            self.config_manager.api_games_limit,
            current_token(self.config_manager),
        )

        worker = ApiWorker(
            fetch_job,
            self.cache,
            mode,
            platform,
            username,
            date,
            game_id,
            limit,
        )
        self._worker = worker
        worker.completed.connect(
            lambda result, w=worker: self._on_fetch_completed(result, w)
        )
        worker.error.connect(
            lambda message, w=worker: self._on_fetch_error(message, w)
        )
        worker.finished.connect(lambda w=worker: remove_worker(w))
        register_worker(worker)
        worker.start()

    @staticmethod
    def _platform_for_url(url: str) -> str | None:
        lowered = url.lower()
        if "lichess.org" in lowered:
            return "lichess"
        if "chess.com" in lowered:
            return "chesscom"
        return None

    def _set_busy(self, busy: bool) -> None:
        self.fetch_btn.set_loading(busy)
        self.cancel_btn.setVisible(busy)
        self.username_input.setEnabled(not busy)
        self.url_input.setEnabled(not busy)
        self.date_picker.setEnabled(not busy)
        self.platform_selector.setEnabled(not busy)
        self.mode_selector.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)

    def _finish_loading(self) -> None:
        self._skeleton.stop()
        self._set_busy(False)
        self._worker = None

    def _on_fetch_completed(self, game_infos: list[GameInfo], worker: ApiWorker) -> None:
        if worker is not self._worker:
            return
        self._finish_loading()

        if not game_infos:
            self._show_state(_STATE_EMPTY)
            self.fetch_empty.emit()
            return

        batch = GameBatch.from_game_infos(
            game_infos,
            self.history_manager.get_game_identity_keys(),
            self._query_summary(),
        )
        self._show_state(_STATE_FORM)
        self.batch_ready.emit(batch)

    def _on_fetch_error(self, err_msg: str, worker: ApiWorker) -> None:
        if worker is not self._worker:
            return
        self._finish_loading()
        message = str(err_msg or tr("dialog.load_game.request_failed"))
        self._error_message.setText(message)
        self._show_state(_STATE_ERROR)
        self.fetch_failed.emit(message)

    def _cancel_fetch(self, *, silent: bool = False, restore_form: bool = True) -> None:
        was_loading = self.state_stack.currentIndex() == _STATE_LOADING
        worker = self._worker
        if worker is not None:
            worker.cancel()
        self._worker = None
        self._finish_loading()
        if restore_form or was_loading:
            self._show_state(_STATE_FORM)
        if not silent:
            ToastManager.info(self, tr("dialog.load_game.fetch_cancelled"))

    def _query_summary(self) -> str:
        query = self._last_query
        if not query:
            return ""
        platform = (
            tr("settings.integrations.platform.lichess")
            if query.get("platform") == "lichess"
            else tr("settings.integrations.platform.chesscom")
        )
        mode = query.get("mode")
        if mode == "url":
            username = query.get("username")
            if query.get("platform") == "chesscom" and username:
                return tr(
                    "dialog.load_game.summary.url_with_user",
                    platform=platform,
                    username=username,
                )
            return tr("dialog.load_game.summary.url", platform=platform)
        username = query.get("username") or tr("dialog.load_game.saved_username")
        if mode == "date":
            date = query.get("date")
            date_text = (
                date.strftime("%b %d, %Y")
                if date
                else tr("dialog.load_game.selected_date")
            )
            return tr(
                "dialog.load_game.summary.date",
                platform=platform,
                username=username,
                date=date_text,
            )
        return tr(
            "dialog.load_game.summary.recent",
            platform=platform,
            username=username,
        )

    def _clear(self) -> None:
        self._cancel_fetch(silent=True)
        self.url_input.clear()
        self._show_state(_STATE_FORM)
        self._on_platform_changed(self.platform_selector.value())

    def deactivate(self) -> None:
        """Called when another dialog tab becomes active; keep entered values."""
        self._cancel_fetch(silent=True, restore_form=False)

    def reset(self) -> None:
        self._clear()
