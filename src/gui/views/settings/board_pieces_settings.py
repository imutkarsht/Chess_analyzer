"""Board rendering and piece set settings."""

from PyQt6.QtCore import QEvent, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    DEFAULT_BOARD_TEXTURE,
    DEFAULT_BOARD_TEXTURE_STRENGTH,
    DEFAULT_BOARD_THEME,
)
from src.gui.board.textures import (
    get_board_texture_spec,
    get_board_textures,
    normalize_board_texture,
    normalize_board_texture_strength,
)
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardGroup,
    CardSelectionIndicator,
    CardSize,
    CardVariant,
    IconLabel,
    InfoButton,
    Label,
    SliderCounter,
    Tabs,
    TabVariant,
    TextRole,
    TextTone,
    ToastManager,
    confirm_dialog,
    show_info_dialog,
)
from src.gui.styles import Styles
from src.gui.theme.palette import BOARD_THEMES
from src.gui.views.settings.board_preview import (
    BoardThemePreview,
    board_swatch,
    board_texture_preview,
    piece_theme_preview,
)
from src.gui.views.settings.components import SettingsBinder, SettingsForm
from src.i18n import tr

_GALLERY_SPACING = 8
_GALLERY_MAX_VISIBLE_ROWS = 3

# piece label, white compact, white descriptive, black compact, black descriptive
_PIECE_HELP_ROWS = (
    (lambda: tr("settings.board.piece.king"), "wk.svg", "white-king.svg", "bk.svg", "black-king.svg"),
    (lambda: tr("settings.board.piece.queen"), "wq.svg", "white-queen.svg", "bq.svg", "black-queen.svg"),
    (lambda: tr("settings.board.piece.rook"), "wr.svg", "white-rook.svg", "br.svg", "black-rook.svg"),
    (lambda: tr("settings.board.piece.bishop"), "wb.svg", "white-bishop.svg", "bb.svg", "black-bishop.svg"),
    (lambda: tr("settings.board.piece.knight"), "wn.svg", "white-knight.svg", "bn.svg", "black-knight.svg"),
    (lambda: tr("settings.board.piece.pawn"), "wp.svg", "white-pawn.svg", "bp.svg", "black-pawn.svg"),
)

_TEXTURE_LABELS = {
    "Plain": lambda: tr("settings.board.texture.plain.label"),
    "Wood": lambda: tr("settings.board.texture.wood.label"),
    "Rock": lambda: tr("settings.board.texture.rock.label"),
    "Steel": lambda: tr("settings.board.texture.steel.label"),
    "Marble": lambda: tr("settings.board.texture.marble.label"),
}

_TEXTURE_DESCRIPTIONS = {
    "Plain": lambda: tr("settings.board.texture.plain.description"),
    "Wood": lambda: tr("settings.board.texture.wood.description"),
    "Rock": lambda: tr("settings.board.texture.rock.description"),
    "Steel": lambda: tr("settings.board.texture.steel.description"),
    "Marble": lambda: tr("settings.board.texture.marble.description"),
}


def _piece_help_content() -> QWidget:
    """Structured body for the piece-theme help dialog: a piece/file table."""
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(10)

    layout.addWidget(Label(tr("settings.board.help.file_names"), role=TextRole.CAPTION_STRONG))

    table = QWidget()
    grid = QGridLayout(table)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(6)

    for column, heading_fn in enumerate((
        lambda: tr("settings.board.help.col_piece"),
        lambda: tr("settings.board.help.col_white"),
        lambda: tr("settings.board.help.col_black"),
    )):
        grid.addWidget(
            Label(
                heading_fn(),
                role=TextRole.CAPTION_STRONG,
                tone=TextTone.SECONDARY,
            ),
            0,
            column,
        )

    for row_index, (piece_fn, wc, wd, bc, bd) in enumerate(_PIECE_HELP_ROWS, start=1):
        grid.addWidget(Label(piece_fn(), role=TextRole.MICRO_STRONG), row_index, 0)
        grid.addWidget(
            Label(
                f"{wc} · {wd}",
                role=TextRole.MONO,
                size=11,
                tone=TextTone.SECONDARY,
            ),
            row_index,
            1,
        )
        grid.addWidget(
            Label(
                f"{bc} · {bd}",
                role=TextRole.MONO,
                size=11,
                tone=TextTone.SECONDARY,
            ),
            row_index,
            2,
        )

    grid.setColumnStretch(1, 1)
    grid.setColumnStretch(2, 1)
    layout.addWidget(table)

    layout.addWidget(
        Label(
            tr("settings.board.help.svg_rules"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
    )
    return body
_GALLERY_PIECE_WIDTH = 150
_GALLERY_PIECE_HEIGHT = 126
_GALLERY_PIECE_MAX_COLUMNS = 4
_GALLERY_BOARD_SIZE = 64
_GALLERY_BOARD_MAX_COLUMNS = 4


class PieceThemeCard(Card):
    """Selectable card previewing one chess piece set."""

    delete_requested = pyqtSignal(str)

    def __init__(self, name: str, preview, parent=None) -> None:
        super().__init__(
            card_id=name,
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(8, 8),
            spacing=4,
            radius=10,
            width=150,
            height=126,
            clickable=True,
            selectable=True,
            selection_indicator=CardSelectionIndicator.RING,
            tooltip=tr("settings.board.piece_card.tooltip", name=name),
            accessible_name=tr("settings.board.piece_card.accessible_name", name=name),
            object_name="PieceThemeCard",
            parent=parent,
        )
        icon = IconLabel(preview, size=84, parent=self)
        icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        label = Label(name, role=TextRole.MICRO, weight=600, parent=self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body_layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignHCenter)
        self.body_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)

        self.delete_button: Button | None = None
        if name != "Standard":
            self.delete_button = Button(
                variant=ButtonVariant.GHOST,
                size=ButtonSize.XS,
                icon="trash-alt",
                icon_position="only",
                danger=True,
                tooltip=tr("settings.board.piece_card.delete_tooltip", name=name),
                on_click=lambda: self.delete_requested.emit(name),
                parent=self,
            )
            self.delete_button.setFixedSize(22, 22)
            self._position_delete_button()
            self.delete_button.raise_()

    def _position_delete_button(self) -> None:
        if self.delete_button is None:
            return
        self.delete_button.move(self.width() - 28, 6)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_delete_button()


class TextureCard(Card):
    """Selectable card previewing one surface texture over the active board theme."""

    def __init__(self, name: str, preview, parent=None) -> None:
        label_fn = _TEXTURE_LABELS.get(name)
        display_name = label_fn() if label_fn else name
        desc_fn = _TEXTURE_DESCRIPTIONS.get(name)
        description = (
            desc_fn() if desc_fn else get_board_texture_spec(name).description
        )
        tooltip = (
            tr(
                "settings.board.texture_card.tooltip_with_desc",
                name=display_name,
                description=description.lower(),
            )
            if description
            else tr("settings.board.texture_card.tooltip", name=display_name)
        )
        super().__init__(
            card_id=name,
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(8, 8),
            spacing=4,
            radius=10,
            width=_GALLERY_PIECE_WIDTH,
            height=_GALLERY_PIECE_HEIGHT,
            clickable=True,
            selectable=True,
            selection_indicator=CardSelectionIndicator.RING,
            tooltip=tooltip,
            accessible_name=tr(
                "settings.board.texture_card.accessible_name",
                name=display_name,
            ),
            parent=parent,
        )
        self._preview = IconLabel(preview, size=84, parent=self)
        self._preview.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self._preview.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        label = Label(display_name, role=TextRole.MICRO, weight=600, parent=self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body_layout.addWidget(
            self._preview, 0, Qt.AlignmentFlag.AlignHCenter
        )
        self.body_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)

    def set_preview(self, preview) -> None:
        self._preview.set_icon(preview)


class BoardPiecesSettings(QGroupBox):
    """Board colours, pieces, textures, and annotation overlays."""

    theme_refreshed = pyqtSignal()

    def __init__(self, config_manager, parent=None):
        super().__init__(tr("settings.board.title"), parent)
        self.config_manager = config_manager
        self.setProperty("settingsCard", True)
        self.board_buttons: dict[str, QPushButton] = {}
        self.piece_buttons: dict[str, PieceThemeCard] = {}
        self.texture_cards: dict[str, TextureCard] = {}
        self.board_group = QButtonGroup(self)
        self.board_group.setExclusive(True)
        self.piece_group = CardGroup(mode="single", parent=self)
        self.piece_group.card_clicked.connect(self._select_piece)
        self.texture_group = CardGroup(mode="single", parent=self)
        self.texture_group.card_clicked.connect(self._select_texture)
        self._gallery_signature: tuple | None = None
        self.setup_ui()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(14)

        self.subtitle = Label(
            tr("settings.board.subtitle"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        outer.addWidget(self.subtitle)

        self.tabs = Tabs(TabVariant.UNDERLINE)
        self.tabs.add_tab(tr("settings.board.tab.boards"))
        self.tabs.add_tab(tr("settings.board.tab.pieces"))
        self.tabs.add_tab(tr("settings.board.tab.textures"))
        self.tabs.current_changed.connect(self._on_tab_changed)
        outer.addWidget(self.tabs, 0, Qt.AlignmentFlag.AlignLeft)

        gallery_row = QHBoxLayout()
        gallery_row.setSpacing(20)

        self.gallery_panel = QWidget()
        Styles.apply_transparent(self.gallery_panel)
        gallery_panel_layout = QVBoxLayout(self.gallery_panel)
        gallery_panel_layout.setContentsMargins(0, 0, 0, 0)
        gallery_panel_layout.setSpacing(10)

        self.gallery_container = QWidget()
        Styles.apply_transparent(self.gallery_container)
        self.gallery_layout = QGridLayout(self.gallery_container)
        self.gallery_layout.setContentsMargins(0, 0, 0, 0)
        self.gallery_layout.setSpacing(_GALLERY_SPACING)
        self.gallery_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )

        self.gallery_scroll = QScrollArea()
        self.gallery_scroll.setObjectName("ThemeGalleryScroll")
        self.gallery_scroll.setWidgetResizable(False)
        self.gallery_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.gallery_scroll.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        self.gallery_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.gallery_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        Styles.apply_transparent(self.gallery_scroll)
        Styles.apply_transparent(self.gallery_scroll.viewport())
        self.gallery_scroll.setWidget(self.gallery_container)
        gallery_panel_layout.addWidget(self.gallery_scroll, 1)

        self.import_theme_btn = Button(
            tr("settings.board.import_btn"),
            ButtonVariant.FILLED,
            icon="folder-open",
            tooltip=tr("settings.board.import_tooltip"),
            on_click=self.import_theme,
            parent=self,
        )
        self.import_theme_btn.setMaximumWidth(170)

        self.theme_help_button = InfoButton(
            tr("settings.board.help_btn"),
            on_click=self.show_theme_help,
            parent=self,
        )
        import_row = QWidget()
        Styles.apply_transparent(import_row)
        import_layout = QHBoxLayout(import_row)
        import_layout.setContentsMargins(0, 0, 0, 0)
        import_layout.setSpacing(6)
        import_layout.addWidget(self.import_theme_btn)
        import_layout.addWidget(self.theme_help_button)
        import_layout.addStretch(1)
        self.import_row = import_row
        self.import_row.setVisible(False)  # Boards is the default tab
        gallery_panel_layout.addWidget(import_row, 0, Qt.AlignmentFlag.AlignLeft)

        gallery_row.addWidget(self.gallery_panel, 0, Qt.AlignmentFlag.AlignTop)
        self.preview = BoardThemePreview(self)
        gallery_row.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        gallery_row.addStretch(1)
        outer.addLayout(gallery_row)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet(Styles.get_divider_style())
        outer.addWidget(divider)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        outer.addWidget(self.form)
        self._add_board_display_rows()

        self._build_board_buttons()
        self._build_piece_buttons()
        self._build_texture_cards()
        self._render_gallery()
        self._sync_theme_selection()
        self._apply_styles()

    # ------------------------------------------------------------------
    # Galleries
    # ------------------------------------------------------------------
    def _build_board_buttons(self) -> None:
        self.board_group.deleteLater()
        self.board_group = QButtonGroup(self)
        self.board_group.setExclusive(True)
        self.board_buttons = {}
        board_texture = normalize_board_texture(self.config_manager.board_texture)
        strength = self._texture_strength()
        for name in BOARD_THEMES:
            # Parent immediately: a parentless QPushButton is a top-level
            # window, and showing one during Settings build pulls macOS out of
            # native full screen.
            button = QPushButton(self)
            button.setObjectName("BoardSwatch")
            button.setCheckable(True)
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            button.setFixedSize(64, 64)
            button.setIconSize(QSize(56, 56))
            button.setIcon(
                QIcon(
                    board_swatch(
                        name,
                        56,
                        texture=board_texture,
                        texture_strength=strength,
                    )
                )
            )
            button.setToolTip(tr("settings.board.board_card.tooltip", name=name))
            button.setAccessibleName(
                tr("settings.board.board_card.accessible_name", name=name)
            )
            button.clicked.connect(lambda _checked=False, n=name: self._select_board(n))
            self.board_group.addButton(button)
            self.board_buttons[name] = button

    def _build_piece_buttons(self) -> None:
        from src.gui.board.piece_themes import get_piece_theme_names

        self.piece_group.clear()
        for button in self.piece_buttons.values():
            button.setParent(None)
            button.deleteLater()
        self.piece_buttons = {}
        board_theme = self.config_manager.board_theme
        board_texture = normalize_board_texture(self.config_manager.board_texture)
        strength = self._texture_strength()
        for name in get_piece_theme_names():
            card = PieceThemeCard(
                name,
                piece_theme_preview(
                    name,
                    board_theme,
                    texture=board_texture,
                    texture_strength=strength,
                ),
                self,
            )
            card.delete_requested.connect(self._delete_theme)
            self.piece_group.add_card(card, name)
            self.piece_buttons[name] = card

    def _build_texture_cards(self) -> None:
        board_theme = self.config_manager.board_theme
        strength = self._texture_strength()
        registered = get_board_textures()
        if tuple(self.texture_cards.keys()) == registered:
            for name, card in self.texture_cards.items():
                card.set_preview(
                    board_texture_preview(
                        name, board_theme, texture_strength=strength
                    )
                )
            return
        self.texture_group.clear()
        for existing in self.texture_cards.values():
            existing.setParent(None)
            existing.deleteLater()
        self.texture_cards = {}
        for name in registered:
            card = TextureCard(
                name,
                board_texture_preview(
                    name, board_theme, texture_strength=strength
                ),
                self,
            )
            self.texture_group.add_card(card, name)
            self.texture_cards[name] = card

    def _gallery_items(self) -> list[QWidget]:
        index = self.tabs.current_index()
        if index == 0:
            return list(self.board_buttons.values())
        if index == 1:
            return list(self.piece_buttons.values())
        return list(self.texture_cards.values())

    def _gallery_metrics(self) -> tuple[int, int, int]:
        if self.tabs.current_index() == 0:
            return (
                _GALLERY_BOARD_SIZE,
                _GALLERY_BOARD_SIZE,
                _GALLERY_BOARD_MAX_COLUMNS,
            )
        return (
            _GALLERY_PIECE_WIDTH,
            _GALLERY_PIECE_HEIGHT,
            _GALLERY_PIECE_MAX_COLUMNS,
        )

    @staticmethod
    def _gallery_column_count(
        available_width: int, item_width: int, max_columns: int
    ) -> int:
        columns = (available_width + _GALLERY_SPACING) // (
            item_width + _GALLERY_SPACING
        )
        return max(1, min(max_columns, columns))

    def _available_gallery_width(self, item_width: int) -> int:
        """Compute gallery width from any enclosing scroll viewport so columns wrap cleanly."""
        preview_w = max(self.preview.width(), self.preview.minimumWidth())
        host_width = self.width()
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea) and parent.viewport().width() > 0:
                vp_width = parent.viewport().width()
                content = parent.widget()
                margins = content.layout().contentsMargins() if content and content.layout() else None
                h_margins = (margins.left() + margins.right()) if margins else 0
                host_width = vp_width - h_margins
                self._watch_viewport(parent.viewport())
                break
            parent = parent.parentWidget()

        available_width = host_width - preview_w - 24
        if available_width <= 0:
            available_width = max(item_width, 600)
        return available_width

    def _watch_viewport(self, viewport: QWidget) -> None:
        if getattr(self, "_watched_viewport", None) is viewport:
            return
        self._watched_viewport = viewport
        viewport.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if (
            obj is getattr(self, "_watched_viewport", None)
            and event.type() == QEvent.Type.Resize
        ):
            self._relayout_gallery()
        return super().eventFilter(obj, event)

    def _relayout_gallery(self, *, force: bool = False) -> None:
        if not hasattr(self, "gallery_scroll"):
            return

        items = self._gallery_items()
        item_width, item_height, max_columns = self._gallery_metrics()
        if not items:
            self.gallery_container.setFixedSize(1, 1)
            self.gallery_scroll.setFixedHeight(0)
            self._gallery_signature = None
            return

        available_width = self._available_gallery_width(item_width)
        columns = min(
            len(items),
            self._gallery_column_count(
                available_width, item_width, max_columns
            ),
        )
        rows = (len(items) + columns - 1) // columns

        scrollbar_pad = 0
        if rows > _GALLERY_MAX_VISIBLE_ROWS:
            scrollbar_pad = max(
                12, self.gallery_scroll.verticalScrollBar().sizeHint().width() + 4
            )
            columns = min(
                len(items),
                self._gallery_column_count(
                    max(item_width, available_width - scrollbar_pad),
                    item_width,
                    max_columns,
                ),
            )
            rows = (len(items) + columns - 1) // columns
            if rows <= _GALLERY_MAX_VISIBLE_ROWS:
                scrollbar_pad = 0

        signature = (
            self.tabs.current_index(),
            len(items),
            columns,
            item_width,
            item_height,
            scrollbar_pad,
        )
        if not force and signature == self._gallery_signature:
            return
        self._gallery_signature = signature

        container_width = (
            columns * item_width + max(0, columns - 1) * _GALLERY_SPACING
        )
        container_height = (
            rows * item_height + max(0, rows - 1) * _GALLERY_SPACING
        )
        self.gallery_container.setFixedSize(
            max(1, container_width), max(1, container_height)
        )
        self.gallery_panel.setFixedWidth(max(180, container_width + scrollbar_pad))

        visible_rows = min(rows, _GALLERY_MAX_VISIBLE_ROWS)
        self.gallery_scroll.setFixedHeight(
            visible_rows * item_height
            + max(0, visible_rows - 1) * _GALLERY_SPACING
        )

        while self.gallery_layout.count():
            self.gallery_layout.takeAt(0)
        for index, item in enumerate(items):
            self.gallery_layout.addWidget(
                item,
                index // columns,
                index % columns,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
            item.show()

    def _render_gallery(self) -> None:
        active = self.tabs.current_index()
        if active != 0:
            for button in self.board_buttons.values():
                button.hide()
        if active != 1:
            for button in self.piece_buttons.values():
                button.hide()
        if active != 2:
            for card in self.texture_cards.values():
                card.hide()

        self.import_theme_btn.setVisible(active == 1)
        self._relayout_gallery(force=True)
        self._apply_button_styles()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._relayout_gallery()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._relayout_gallery()

    def _apply_button_styles(self) -> None:
        """Board swatches use QSS chrome; PieceThemeCard & TextureCard own Card rendering."""
        for button in self.board_buttons.values():
            button.style().unpolish(button)
            button.style().polish(button)
        for card in self.piece_buttons.values():
            card.refresh_styles()
        for card in self.texture_cards.values():
            card.refresh_styles()

    def _on_tab_changed(self, index: int) -> None:
        # Import and its help affordance belong to the Pieces tab only;
        # texture and board galleries never import piece sets.
        self.import_row.setVisible(index == 1)
        self._render_gallery()

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------
    def _texture_strength(self) -> int:
        raw = getattr(
            self.config_manager,
            "board_texture_strength",
            DEFAULT_BOARD_TEXTURE_STRENGTH,
        )
        return normalize_board_texture_strength(raw)

    def _refresh_swatch_icons(self) -> None:
        board_texture = normalize_board_texture(self.config_manager.board_texture)
        strength = self._texture_strength()
        for name, button in self.board_buttons.items():
            button.setIcon(
                QIcon(
                    board_swatch(
                        name,
                        56,
                        texture=board_texture,
                        texture_strength=strength,
                    )
                )
            )

    def _select_board(self, name: str) -> None:
        if name not in self.board_buttons:
            return
        self.config_manager.set("board_theme", name)
        self._build_piece_buttons()
        self._build_texture_cards()
        if self.tabs.current_index() != 0:
            self._render_gallery()
        self._sync_theme_selection()
        self.theme_refreshed.emit()

    def _select_piece(self, name: str) -> None:
        if name not in self.piece_buttons:
            return
        self.config_manager.set("piece_theme", name)
        if self.tabs.current_index() != 1:
            self._render_gallery()
        self._sync_theme_selection()
        self.theme_refreshed.emit()

    def _select_texture(self, name: str) -> None:
        if name not in self.texture_cards:
            return
        self.config_manager.set("board_texture", name)
        self._refresh_swatch_icons()
        self._build_piece_buttons()
        if self.tabs.current_index() != 2:
            self._render_gallery()
        self._sync_theme_selection()
        self.theme_refreshed.emit()

    def _delete_theme(self, name: str) -> None:
        if name == "Standard":
            return
        if not confirm_dialog(
            self,
            tr("settings.board.delete_dialog.title"),
            tr("settings.board.delete_dialog.message", name=name),
            confirm_label=tr("settings.board.delete_dialog.confirm"),
            danger=True,
        ):
            return

        from src.gui.board.piece_themes import delete_theme

        if not delete_theme(name):
            ToastManager.error(self, tr("settings.board.delete_failed", name=name))
            return

        was_active = self.config_manager.piece_theme == name
        if was_active:
            self.config_manager.set("piece_theme", "Standard")

        self._build_piece_buttons()
        self._render_gallery()
        self._sync_theme_selection()
        if was_active:
            self.theme_refreshed.emit()
        ToastManager.success(self, tr("settings.board.delete_success", name=name))

    def _sync_theme_selection(self) -> None:
        board_theme = self.config_manager.board_theme
        if board_theme not in self.board_buttons:
            board_theme = DEFAULT_BOARD_THEME
        for name, button in self.board_buttons.items():
            button.setChecked(name == board_theme)

        piece_theme = self.config_manager.piece_theme
        if piece_theme not in self.piece_buttons:
            piece_theme = "Standard"
        self.piece_group.set_selected_ids([piece_theme], emit=False)

        board_texture = normalize_board_texture(self.config_manager.board_texture)
        if board_texture not in self.texture_cards:
            board_texture = DEFAULT_BOARD_TEXTURE
        self.texture_group.set_selected_ids([board_texture], emit=False)

        self.preview.set_themes(
            board_theme,
            piece_theme,
            board_texture,
            self._texture_strength(),
        )

    def _on_texture_strength_dragged(self, value: int) -> None:
        board_theme = self.config_manager.board_theme
        piece_theme = self.config_manager.piece_theme
        board_texture = normalize_board_texture(self.config_manager.board_texture)
        self.preview.set_themes(
            board_theme,
            piece_theme,
            board_texture,
            int(value),
        )

    def _on_texture_strength_committed(self, _value) -> None:
        self._refresh_swatch_icons()
        self._build_texture_cards()
        self._build_piece_buttons()
        self._render_gallery()
        self._sync_theme_selection()
        self.theme_refreshed.emit()

    # ------------------------------------------------------------------
    # Display rows
    # ------------------------------------------------------------------
    def _add_board_display_rows(self):
        self.texture_strength_input = SliderCounter(
            0,
            100,
            step=5,
            parent=self,
            format_value=lambda val: f"{int(val)}%",
        )
        self.texture_strength_input.setMaximumWidth(240)
        self.texture_strength_input.slider.valueChanged.connect(
            self._on_texture_strength_dragged
        )
        self.binder.add(
            "board_texture_strength",
            self.texture_strength_input,
            hint=tr("settings.board.texture_strength_hint"),
            width=None,
            on_change=self._on_texture_strength_committed,
        )
        self.coordinates_checkbox = self.binder.add(
            "board_show_coordinates",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )
        self.classification_checkbox = self.binder.add(
            "board_show_classification",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )
        self.best_move_arrow_checkbox = self.binder.add(
            "board_show_best_move_arrow",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )
        self.last_move_checkbox = self.binder.add(
            "board_show_last_move",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )
        self.eval_bar_checkbox = self.binder.add(
            "board_show_eval_bar",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )
        self.wheel_navigation_checkbox = self.binder.add(
            "board_wheel_navigation",
            on_change=lambda _value: self.theme_refreshed.emit(),
        )

    def show_theme_help(self) -> None:
        """Explain the accepted piece-theme files and rules."""
        show_info_dialog(
            self,
            tr("settings.board.help.title"),
            tr("settings.board.help.lead"),
            content=_piece_help_content(),
            max_width=560,
        )

    def import_theme(self):
        from src.gui.board.piece_themes import (
            find_duplicate_theme,
            import_theme_from_folder,
            validate_theme_folder,
        )

        folder = QFileDialog.getExistingDirectory(
            self,
            tr("settings.board.import.dialog_title"),
            "",
            QFileDialog.Option.ShowDirsOnly,
        )
        if not folder:
            return
        is_valid, errors = validate_theme_folder(folder)
        if not is_valid:
            ToastManager.error(
                self,
                tr("settings.board.import.invalid", errors="; ".join(errors)),
            )
            return

        duplicate = find_duplicate_theme(folder)
        if duplicate is not None:
            if duplicate in self.piece_buttons:
                self._select_piece(duplicate)
            if duplicate == "Standard":
                ToastManager.info(
                    self,
                    tr("settings.board.import.duplicate_standard"),
                )
            else:
                ToastManager.info(
                    self,
                    tr("settings.board.import.duplicate_named", name=duplicate),
                )
            return

        theme_name = import_theme_from_folder(folder)
        if theme_name is None:
            ToastManager.error(self, tr("settings.board.import.failed"))
            return

        self._build_piece_buttons()
        self._select_piece(theme_name)
        ToastManager.success(
            self, tr("settings.board.import.success", name=theme_name)
        )

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self):
        self.binder.load()
        self._refresh_swatch_icons()
        self._build_texture_cards()
        self._build_piece_buttons()
        self._sync_theme_selection()

    def set_advanced_visible(self, visible):
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.tabs.refresh_styles()
        self.form.refresh_styles()
        self.texture_strength_input.refresh_styles()
        self._apply_button_styles()
        self._sync_theme_selection()

    def _apply_styles(self) -> None:
        self.tabs.refresh_styles()
        self._apply_button_styles()
