"""Layout and theme-refresh behaviour for the Opening Explorer page."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from src.gui.analysis.captured import CapturedPiecesWidget
from src.gui.analysis.moves.controls import MoveControls
from src.gui.analysis.moves.view import MoveListView
from src.gui.analysis.variation import VariationGraph
from src.gui.board import Board, BoardConfig, BoardPanel
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Checkbox,
    CheckboxVariant,
    ElidedLabel,
    Label,
    RichTextLabel,
    SegmentedControl,
    Select,
    SelectSize,
    TextRole,
    TextTone,
)
from src.gui.engine_lines import EngineLinesConfig, EngineLinesWidget
from src.gui.resources import ResourceManager
from src.gui.styles import Styles
from src.i18n import tr


class ExplorerUiMixin:
    """Builds the page chrome and rebuilds its palette-derived styles."""

    def setup_ui(self):
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self._build_header_bar(main_layout)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(2)

        self._build_left_panel()
        self._build_right_panel()

        self.splitter.setSizes([700, 450])
        main_layout.addWidget(self.splitter, 1)

    # ------------------------------------------------------------------
    # Construction
    # ------------------------------------------------------------------

    def _build_header_bar(self, main_layout: QVBoxLayout) -> None:
        self.header_bar = QFrame()
        self.header_bar.setObjectName("ExplorerHeaderBar")
        header_layout = QHBoxLayout(self.header_bar)
        header_layout.setContentsMargins(20, 6, 20, 6)

        self.title_lbl = Label(
            tr("explorer.title"),
            role=TextRole.SUBHEADING,
            weight=700,
        )
        header_layout.addWidget(self.title_lbl)

        self.opening_badge = ElidedLabel(
            tr("explorer.opening_empty"),
            role=TextRole.BODY,
            tone=TextTone.SECONDARY,
        )
        header_layout.addSpacing(12)
        header_layout.addWidget(self.opening_badge, 1)

        self.btn_flip = Button(
            tr("explorer.action.flip_board"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("explorer.action.flip_board_tooltip"),
            on_click=self._flip_board,
        )
        header_layout.addWidget(self.btn_flip)

        self.btn_copy_fen = Button(
            tr("explorer.action.copy_fen"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("explorer.action.copy_fen_tooltip"),
            on_click=self._copy_fen,
        )
        header_layout.addWidget(self.btn_copy_fen)

        self.btn_copy_pgn = Button(
            tr("explorer.action.copy_pgn"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("explorer.action.copy_pgn_tooltip"),
            on_click=self._copy_pgn,
        )
        header_layout.addWidget(self.btn_copy_pgn)

        self.btn_play_here = Button(
            tr("play.handoff.play_from_here"),
            ButtonVariant.HOLLOW,
            ButtonSize.SM,
            tooltip=tr("play.handoff.play_from_here_tooltip"),
            on_click=self._play_from_here,
        )
        header_layout.addWidget(self.btn_play_here)

        main_layout.addWidget(self.header_bar)

    def _build_left_panel(self) -> None:
        self.left_panel = QWidget()
        Styles.apply_background(self.left_panel)
        self.left_layout = QVBoxLayout(self.left_panel)
        self.left_layout.setContentsMargins(8, 8, 8, 8)
        self.left_layout.setSpacing(6)

        self.black_header_widget = self._build_player_header(
            tr("dialog.promotion.black"),
            side="black",
            label_attr="lbl_black",
            captured_attr="captured_black",
        )
        self.white_header_widget = self._build_player_header(
            tr("dialog.promotion.white"),
            side="white",
            label_attr="lbl_white",
            captured_attr="captured_white",
        )

        self.board_widget = Board(BoardConfig(classification_overlay="last_move"))
        self.board_widget.move_made.connect(self.on_move_made)
        # Same free-board audio as the landing board: user moves and rejected
        # attempts resolve to sound events; replayed positions stay silent.
        self.board_widget.sound_event.connect(self.on_sound_event)
        self.board_panel = BoardPanel(
            self.board_widget,
            self.white_header_widget,
            self.black_header_widget,
        )
        self.left_layout.addWidget(self.board_panel, stretch=1)

        self.variation_graph = VariationGraph()
        self.left_layout.addWidget(self.variation_graph)

        self.splitter.addWidget(self.left_panel)

    def _build_player_header(
        self, title: str, *, side: str, label_attr: str, captured_attr: str
    ) -> QWidget:
        widget = QWidget()
        layout = QHBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)

        label = Label(title, role=TextRole.SUBHEADING, weight=700)
        captured = CapturedPiecesWidget(side=side)

        layout.addWidget(label)
        layout.addWidget(captured)
        layout.addStretch()

        setattr(self, label_attr, label)
        setattr(self, captured_attr, captured)
        return widget

    def _build_right_panel(self) -> None:
        self.right_panel = QWidget()
        Styles.apply_background(self.right_panel)
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(8, 8, 12, 8)
        right_layout.setSpacing(6)

        self._build_toggles(right_layout)
        self._build_engine_lines(right_layout)
        self._build_book_section(right_layout)
        self._build_moves_section(right_layout)

        self.engine_status_label = Label(
            "",
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
        )
        right_layout.addWidget(self.engine_status_label)

        self.splitter.addWidget(self.right_panel)

    def _build_toggles(self, right_layout: QVBoxLayout) -> None:
        toggles_layout = QHBoxLayout()
        toggles_layout.setContentsMargins(0, 0, 0, 4)
        toggles_layout.setSpacing(8)

        self.chk_classify = Checkbox(tr("explorer.toggle.classify"), CheckboxVariant.COMPACT)
        self.chk_classify.setChecked(self.classify_enabled)
        self.chk_classify.setToolTip(tr("explorer.toggle.classify_tooltip"))
        self.chk_classify.toggled.connect(self.on_classify_toggled)

        self.chk_legal = Checkbox(tr("explorer.toggle.legal"), CheckboxVariant.COMPACT)
        self.chk_legal.setChecked(True)
        self.chk_legal.setToolTip(tr("explorer.toggle.legal_tooltip"))
        self.chk_legal.toggled.connect(self.on_legal_moves_toggled)

        engine_default = bool(
            getattr(self.config_manager, "engine_lines_enabled", True)
        )
        self.chk_engine = Checkbox(tr("explorer.toggle.engine"), CheckboxVariant.COMPACT)
        self.chk_engine.setChecked(engine_default)
        self.chk_engine.setToolTip(tr("explorer.toggle.engine_tooltip"))
        self.chk_engine.toggled.connect(self.on_engine_toggled)

        self.chk_cache = Checkbox(tr("explorer.toggle.cache"), CheckboxVariant.COMPACT)
        self.chk_cache.setChecked(True)
        self.chk_cache.setToolTip(tr("explorer.toggle.cache_tooltip"))

        for chk in (self.chk_classify, self.chk_legal, self.chk_engine, self.chk_cache):
            toggles_layout.addWidget(chk)

        right_layout.addLayout(toggles_layout)

    def _build_engine_lines(self, right_layout: QVBoxLayout) -> None:
        self.lines_widget = EngineLinesWidget(
            EngineLinesConfig(empty_text=tr("explorer.engine.enable_hint"))
        )
        self.lines_widget.line_clicked.connect(self.on_engine_line_clicked)
        self.lines_widget.setVisible(self.chk_engine.isChecked())
        right_layout.addWidget(self.lines_widget, stretch=0)

    def _build_book_section(self, right_layout: QVBoxLayout) -> None:
        controls_row = QHBoxLayout()
        controls_row.setContentsMargins(0, 0, 0, 0)
        controls_row.setSpacing(8)
        controls_row.addWidget(
            Label(tr("explorer.book.source_label"), role=TextRole.MICRO, tone=TextTone.MUTED)
        )
        self.book_source_control = SegmentedControl(
            (
                (tr("explorer.book.source.auto"), "auto"),
                (tr("explorer.book.source.lichess"), "lichess"),
                (tr("explorer.book.source.polyglot"), "polyglot"),
                (tr("explorer.book.source.eco"), "eco"),
            ),
            value=self._book_source(),
            parent=self,
        )
        self.book_source_control.valueChanged.connect(
            self._on_book_source_changed
        )
        controls_row.addWidget(self.book_source_control)
        controls_row.addSpacing(8)
        self.book_select_label = Label(
            tr("explorer.book.book_label"), role=TextRole.MICRO, tone=TextTone.MUTED
        )
        controls_row.addWidget(self.book_select_label)
        self.book_select = Select(
            [(tr("explorer.book.all_enabled"), "")],
            value="",
            size=SelectSize.SM,
            min_width=170,
            on_change=self._on_book_selected,
            parent=self,
        )
        controls_row.addWidget(self.book_select)
        self.inspect_book_btn = Button(
            variant=ButtonVariant.GHOST,
            size=ButtonSize.XS,
            icon="search",
            icon_position="only",
            tooltip=tr("explorer.book.inspect_tooltip"),
            on_click=self._open_book_inspector,
            parent=self,
        )
        controls_row.addWidget(self.inspect_book_btn)
        controls_row.addStretch(1)
        right_layout.addLayout(controls_row)
        self._refresh_book_select()

        self.book_toggle = Button(
            tr("explorer.book.toggle_initial"),
            ButtonVariant.GHOST,
            checkable=True,
            align="left",
            tooltip=tr("explorer.book.collapse_tooltip"),
            on_click=None,
        )
        self.book_toggle.setChecked(True)
        self.book_toggle.toggled.connect(self._toggle_book)
        right_layout.addWidget(self.book_toggle)

        self.explorer_hint = Label(
            "",
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
            wrap=True,
        )
        self.explorer_hint.hide()
        right_layout.addWidget(self.explorer_hint)

        self.book_scroll = QScrollArea()
        self.book_scroll.setObjectName("BookScroll")
        self.book_scroll.setWidgetResizable(True)
        self.book_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )

        self.book_container = QWidget()
        Styles.apply_background(self.book_container, "surface")
        self.book_layout = QVBoxLayout(self.book_container)
        self.book_layout.setContentsMargins(0, 0, 0, 0)
        self.book_layout.setSpacing(0)
        self.book_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.book_scroll.setWidget(self.book_container)

        right_layout.addWidget(self.book_scroll, stretch=1)

        self.lichess_attribution = RichTextLabel(
            "",
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        self.lichess_attribution.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.lichess_attribution.setOpenExternalLinks(True)
        self.lichess_attribution.setToolTip(tr("explorer.book.lichess_tooltip"))
        self.lichess_attribution.setVisible(False)
        right_layout.addWidget(self.lichess_attribution)
        self._refresh_attribution_text()

    def _build_moves_section(self, right_layout: QVBoxLayout) -> None:
        moves_header = QHBoxLayout()
        moves_header.setContentsMargins(0, 0, 0, 0)
        moves_header.setSpacing(8)

        self.move_list_label = Label(tr("explorer.moves_label"), role=TextRole.BODY_LARGE, weight=700)
        moves_header.addWidget(self.move_list_label)
        moves_header.addStretch(1)

        self.btn_reset_board = Button(
            tr("explorer.action.reset"),
            ButtonVariant.GHOST,
            ButtonSize.SM,
            icon="undo",
            tooltip=tr("explorer.action.reset_tooltip"),
            on_click=self.reset_to_initial,
        )
        self.btn_reset_board.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        moves_header.addWidget(self.btn_reset_board)
        right_layout.addLayout(moves_header)

        self.move_list_view = MoveListView(variant="explorer")
        self.move_list_view.move_selected.connect(self.on_move_list_clicked)

        self.move_controls = MoveControls(variant="explorer")
        self.move_list_view.state_changed.connect(
            self.move_controls.set_navigation_state
        )
        self.move_controls.first_clicked.connect(
            lambda: self.on_move_list_clicked(-1)
        )
        self.move_controls.prev_clicked.connect(
            lambda: self.on_move_list_clicked(self.move_list_view.current_index - 1)
        )
        self.move_controls.next_clicked.connect(
            lambda: self.on_move_list_clicked(self.move_list_view.current_index + 1)
        )
        self.move_controls.last_clicked.connect(
            lambda: self.on_move_list_clicked(len(self.move_history) - 1)
        )
        self.move_controls.set_navigation_state(-1, 0)

        right_layout.addWidget(self.move_list_view, stretch=1)
        right_layout.addWidget(self.move_controls)

    def _refresh_attribution_text(self) -> None:
        link = (
            '<a href="https://lichess.org" '
            f'style="color: {Styles.COLOR_ACCENT}; text-decoration: none;">'
            "lichess.org</a>"
        )
        self.lichess_attribution.setText(tr("explorer.book.powered_by", link=link))

    # ------------------------------------------------------------------
    # Theme refresh
    # ------------------------------------------------------------------

    def refresh_styles(self):
        """Refresh data-driven children; view chrome is owned by global QSS."""
        self.captured_white.refresh_styles()
        self.captured_black.refresh_styles()
        self.lines_widget.refresh_styles()
        self._refresh_attribution_text()
        skeleton = getattr(self, "_book_skeleton", None)
        if skeleton is not None:
            skeleton.refresh_styles()
        self.move_list_view.refresh_styles()
        self.move_controls.refresh_styles()
        if hasattr(self, "variation_graph"):
            self.variation_graph.refresh_styles()
        self.book_source_control.refresh_styles()
        self.book_select.refresh_styles()
        self.inspect_book_btn.refresh_styles()

    def on_sound_event(self, event: str) -> None:
        """Play the sound event resolved by the explorer board."""
        ResourceManager().play_sound(event)
