"""Book-row rendering for the Opening Explorer page."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QHBoxLayout, QLayout

from src.backend.analysis.chess_utils import position_key
from src.gui.components import (
    BookWeightBar,
    ElidedLabel,
    IconLabel,
    Label,
    TextRole,
    TextTone,
)
from src.gui.views.explorer.book_row import BookRowWidget
from src.gui.views.explorer.book_skeleton import ExplorerBookSkeleton
from src.gui.views.explorer.ratio_bar import RatioBar
from src.i18n import tr
from src.utils.logger import logger


class ExplorerBookMixin:
    """Builds local/Polyglot/Lichess rows and owns the loading skeleton."""

    def _book_source(self) -> str:
        try:
            return self.config_manager.polyglot_explorer_source
        except Exception:
            return "auto"

    def _active_book_id(self) -> str:
        try:
            return self.config_manager.polyglot_active_book
        except Exception:
            return ""

    def _book_name(self, book_id: str) -> str:
        service = getattr(self, "polyglot_service", None)
        for book in getattr(service, "books", ()):
            if book.id == book_id:
                return book.name
        return ""

    def _book_source_labels(self, source_ids) -> str:
        names = [self._book_name(book_id) for book_id in source_ids]
        names = [name for name in names if name]
        if not names:
            return ""
        if len(names) <= 2:
            return " + ".join(names)
        return tr("explorer.book.more_sources", first=names[0], extra=len(names) - 1)

    def _refresh_book_sources(self) -> None:
        control = getattr(self, "book_source_control", None)
        if control is None:
            return
        available = {"auto", "eco"}
        try:
            from src.backend.api.import_limits import current_token

            if current_token(self.config_manager):
                available.add("lichess")
        except Exception:
            pass
        service = getattr(self, "polyglot_service", None)
        if any(book.enabled for book in getattr(service, "books", ())):
            available.add("polyglot")

        for value in ("auto", "lichess", "polyglot", "eco"):
            control.button(value).setVisible(value in available)

        if control.value() not in available:
            control.set_value("auto", emit=False)
            self.config_manager.set("polyglot_explorer_source", "auto")
            if hasattr(self, "book_select"):
                self._refresh_book_select()

    def _refresh_book_select(self) -> None:
        control = getattr(self, "book_source_control", None)
        if control is not None:
            control.set_value(self._book_source(), emit=False)
        select = getattr(self, "book_select", None)
        if select is None:
            return
        service = getattr(self, "polyglot_service", None)
        books = getattr(service, "books", ())
        active = self._active_book_id()
        if active not in {book.id for book in books}:
            active = ""
        select.set_options(
            [(tr("explorer.book.all_enabled"), "")]
            + [(book.name, book.id) for book in books],
            preserve_value=False,
        )
        select.set_current_index(select.find_value(active), emit=False)
        show_local = self._book_source() in {"auto", "polyglot"}
        visible = len(books) > 1 and show_local
        select.setVisible(visible)
        label = getattr(self, "book_select_label", None)
        if label is not None:
            label.setVisible(visible)
        inspect = getattr(self, "inspect_book_btn", None)
        if inspect is not None:
            inspect.setVisible(bool(books) and show_local)

    def _on_book_source_changed(self, source: str) -> None:
        self.config_manager.set("polyglot_explorer_source", source)
        self._sync_polyglot_service()
        self._refresh_book_select()
        self.update_opening_db(self.board_widget.board.fen())

    def _on_book_selected(self, book_id) -> None:
        self.config_manager.set("polyglot_active_book", str(book_id or ""))
        self.update_opening_db(self.board_widget.board.fen())

    def _open_book_inspector(self) -> None:
        service = getattr(self, "polyglot_service", None)
        books = getattr(service, "books", ())
        if not books:
            return
        active = self._active_book_id()
        book = next(
            (item for item in books if item.id == active), books[0]
        )
        from src.gui.dialogs.book_inspector_dialog import (
            open_book_inspector_overlay,
        )

        open_book_inspector_overlay(
            self,
            book.name,
            book.path,
            board=self.board_widget.board,
        )

    # ------------------------------------------------------------------
    # Row widgets
    # ------------------------------------------------------------------

    def _get_piece_pixmap(self, symbol, size=18):
        dpr = max(1.0, float(self.devicePixelRatioF()))
        cache_key = (symbol, size, dpr)
        if cache_key not in self._piece_pixmap_cache:
            from src.gui.board.canvas import cached_piece_pixmap
            from src.gui.board.piece_themes import get_current_theme_name

            pixmap = cached_piece_pixmap(
                get_current_theme_name(),
                symbol,
                max(1, round(size * dpr)),
                dpr=dpr,
            )
            self._piece_pixmap_cache[cache_key] = (
                pixmap if not pixmap.isNull() else None
            )
        return self._piece_pixmap_cache[cache_key]

    def _create_book_row_widget(
        self,
        san,
        info_text,
        piece_symbol=None,
        stats=None,
        *,
        share: float | None = None,
        source_label: str = "",
        tooltip: str = "",
    ):
        row_widget = BookRowWidget(san, on_click=self.on_book_move_clicked, parent=self)
        if tooltip:
            row_widget.setToolTip(tooltip)
        row_layout = QHBoxLayout(row_widget)
        row_layout.setContentsMargins(14, 8, 14, 8)
        row_layout.setSpacing(8)

        left_layout = QHBoxLayout()
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        if piece_symbol:
            pixmap = self._get_piece_pixmap(piece_symbol)
            if pixmap:
                piece_label = IconLabel(pixmap, size=18)
                piece_label.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents
                )
                left_layout.addWidget(piece_label)

        lbl_san = Label(san, role=TextRole.SUBHEADING, size=15, weight=700)
        # The row owns the click and tooltip; child labels must not swallow
        # the hover before it reaches the row.
        lbl_san.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        left_layout.addWidget(lbl_san)

        row_layout.addLayout(left_layout)

        if share is not None:
            row_layout.addStretch()
            right_layout = QHBoxLayout()
            right_layout.setContentsMargins(0, 0, 0, 0)
            right_layout.setSpacing(8)
            if source_label:
                lbl_source = Label(
                    source_label,
                    role=TextRole.MICRO,
                    tone=TextTone.MUTED,
                )
                lbl_source.setAttribute(
                    Qt.WidgetAttribute.WA_TransparentForMouseEvents
                )
                right_layout.addWidget(lbl_source)
            right_layout.addWidget(BookWeightBar(share, self))
            row_layout.addLayout(right_layout)
        elif stats:
            w_pct, d_pct, b_pct, count_str = stats
            row_layout.addStretch()

            right_layout = QHBoxLayout()
            right_layout.setContentsMargins(0, 0, 0, 0)
            right_layout.setSpacing(12)

            lbl_count = Label(
                count_str,
                role=TextRole.BODY,
                weight=500,
                tone=TextTone.MUTED,
            )
            lbl_count.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            right_layout.addWidget(lbl_count)

            ratio_bar = RatioBar(w_pct, d_pct, b_pct, self)
            right_layout.addWidget(ratio_bar)
            row_layout.addLayout(right_layout)
        elif info_text:
            lbl_info = ElidedLabel(
                info_text,
                role=TextRole.BODY,
                tone=TextTone.SECONDARY,
                parent=row_widget,
            )
            lbl_info.setMinimumWidth(0)
            lbl_info.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            row_layout.addWidget(lbl_info, 1)

        return row_widget

    # ------------------------------------------------------------------
    # List lifecycle
    # ------------------------------------------------------------------

    def _clear_book_rows(self) -> None:
        self._clear_book_skeleton()
        for widget in self._book_row_widgets:
            self.book_layout.removeWidget(widget)
            # Hide and detach immediately: deleteLater() only runs on the next
            # event-loop turn, and until then stale rows keep painting over the
            # freshly built list.
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        self._book_row_widgets = []
        self._current_book_count = 0
        self.book_container.setMinimumHeight(0)
        # The book container is transparent, so removed rows would otherwise
        # leave ghost pixels behind until the parent repaints.
        self.book_container.update()

    def _clear_book_skeleton(self) -> None:
        skeleton = getattr(self, "_book_skeleton", None)
        if skeleton is None:
            return
        skeleton.stop()
        self.book_layout.removeWidget(skeleton)
        skeleton.hide()
        skeleton.setParent(None)
        skeleton.deleteLater()
        self._book_skeleton = None

    def _finalize_book_layout(self) -> None:
        """Let the container grow so the scroll area scrolls instead of squeezing."""
        self.book_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self.book_layout.activate()
        self.book_container.setMinimumHeight(self.book_layout.sizeHint().height())
        self.book_container.update()

    def _update_book_toggle(self, suffix: str = "", *, loading: bool = False) -> None:
        arrow = "▼" if self.book_toggle.isChecked() else "▶"
        self.book_toggle.setToolTip(
            tr("explorer.book.collapse_tooltip")
            if self.book_toggle.isChecked()
            else tr("explorer.book.expand_tooltip")
        )
        if loading:
            self.book_toggle.setText(tr("explorer.book.toggle_loading", arrow=arrow))
            self.book_toggle.show()
            self.book_scroll.setVisible(self.book_toggle.isChecked())
            return
        self.book_toggle.setText(
            tr(
            "explorer.book.toggle_count",
            arrow=arrow,
            count=self._current_book_count,
            suffix=suffix,
        )
        )
        if self._current_book_count > 0:
            self.book_toggle.show()
            self.book_scroll.setVisible(self.book_toggle.isChecked())
        else:
            self.book_toggle.hide()
            self.book_scroll.hide()

    def _toggle_book(self, checked):
        self.book_scroll.setVisible(checked)
        self._update_book_toggle(loading=self._book_skeleton is not None)

    def _show_book_skeleton(self) -> None:
        """Replace the list with placeholder rows while Lichess is fetched."""
        self._clear_book_rows()
        skeleton = ExplorerBookSkeleton(self.book_container)
        self._book_skeleton = skeleton
        self.book_layout.addWidget(skeleton)
        skeleton.start()
        self.lichess_attribution.setVisible(False)
        self._update_book_toggle(loading=True)
        self._finalize_book_layout()

    # ------------------------------------------------------------------
    # Local book sources
    # ------------------------------------------------------------------

    def _polyglot_probe(self):
        service = getattr(self, "polyglot_service", None)
        if service is None:
            return None
        active = self._active_book_id()
        if active and active not in {book.id for book in service.books}:
            active = ""
        try:
            return service.probe(self.board_widget.board, book_id=active or None)
        except (OSError, ValueError, RuntimeError) as exc:
            logger.warning(f"Polyglot query failed: {exc}", exc_info=True)
            return None

    def _lookup_book_move_name(self, board, move) -> str:
        try:
            child = board.copy(stack=False)
            child.push(move)
            node_id = self.opening_db.get_node_by_fen(
                position_key(child.fen())
            )
            if node_id is None:
                return ""
            openings = self.opening_db.get_openings_at_node(node_id)
            if not openings:
                return ""
            eco, name = max(openings, key=lambda item: len(item[1]))
            return f"{eco} · {name}" if name else eco
        except Exception:
            return ""

    def _render_polyglot_rows(self) -> bool:
        board = self.board_widget.board
        probe = self._polyglot_probe()
        if probe is None or not probe.entries:
            return False

        for item in probe.entries:
            piece = board.piece_at(item.move.from_square)
            source_label = self._book_source_labels(item.sources)
            eco_name = self._lookup_book_move_name(board, item.move)
            tooltip_parts = [tr("explorer.book.weight", weight=item.weight)]
            if item.learn:
                tooltip_parts.append(tr("explorer.book.learn", learn=item.learn))
            if eco_name:
                tooltip_parts.append(eco_name)
            row_widget = self._create_book_row_widget(
                item.san,
                None,
                piece.symbol() if piece else None,
                share=item.share,
                source_label=source_label,
                tooltip=" · ".join(tooltip_parts),
            )
            self.book_layout.addWidget(row_widget)
            self._book_row_widgets.append(row_widget)
        return True

    def _render_eco_rows(self, node_id) -> bool:
        entries = self._sqlite_book_entries(node_id)
        for san, move_name, piece_symbol in entries:
            row_widget = self._create_book_row_widget(
                san, move_name, piece_symbol
            )
            self.book_layout.addWidget(row_widget)
            self._book_row_widgets.append(row_widget)
        return bool(entries)

    def _draw_local_book(self, node_id, *, source: str | None = None) -> int:
        """Render the configured offline opening source; return the row count."""
        self._clear_book_rows()
        source = source or self._book_source()

        polyglot_used = False
        if source in {"auto", "polyglot"}:
            polyglot_used = self._render_polyglot_rows()
        if not polyglot_used and source in {"auto", "eco", "lichess"}:
            self._render_eco_rows(node_id)

        self._current_book_count = len(self._book_row_widgets)
        if polyglot_used:
            active = self._active_book_id()
            suffix = (
                f"  · {self._book_name(active)}"
                if source == "polyglot" and active
                else tr("explorer.book.source_polyglot") if source == "polyglot"
                else tr("explorer.book.source_local")
            )
        elif self._current_book_count:
            suffix = tr("explorer.book.source_eco")
        else:
            suffix = ""
        self._update_book_toggle(suffix)
        self._finalize_book_layout()
        return self._current_book_count

    def _sqlite_book_entries(
        self, node_id
    ) -> list[tuple[str, str, str | None]]:
        """Resolve child moves without mutating the live board."""
        if node_id is None:
            return []
        try:
            candidates = self.opening_db.get_children(node_id)
        except Exception as e:
            logger.warning(f"Error reading SQLite book moves: {e}")
            return []

        board = self.board_widget.board
        entries: list[tuple[str, str, str | None]] = []
        for san in candidates:
            try:
                move = board.parse_san(san)
                child_board = board.copy()
                child_board.push(move)
                child_fen = position_key(child_board.fen())

                move_name = ""
                child_node_id = self.opening_db.get_node_by_fen(child_fen)
                if child_node_id is not None:
                    child_openings = self.opening_db.get_openings_at_node(
                        child_node_id
                    )
                    if child_openings:
                        move_name = max(
                            child_openings, key=lambda x: len(x[1])
                        )[1]

                piece = board.piece_at(move.from_square)
                entries.append((san, move_name, piece.symbol() if piece else None))
            except Exception as e:
                logger.warning(f"Error processing SQLite book move {san}: {e}")
        return entries

    def _draw_local_book_fallback(self) -> None:
        """Show the local book after the online request failed or returned nothing."""
        opening_db = getattr(self, "opening_db", None)
        if opening_db is None or getattr(opening_db, "_conn", None) is None:
            return
        node_id = opening_db.get_node_by_fen(
            position_key(self.board_widget.board.fen())
        )
        self._draw_local_book(node_id, source="auto")
        if self._current_book_count:
            self._update_book_toggle(tr("explorer.book.source_local"))
        self.lichess_attribution.setVisible(False)
        self.board_widget.draw_interactive_overlays()

    # ------------------------------------------------------------------
    # Lichess rows
    # ------------------------------------------------------------------

    @staticmethod
    def _format_count(total: int) -> str:
        if total >= 1_000_000:
            return f"{total / 1_000_000:.1f}M"
        if total >= 1000:
            return f"{total / 1000:.1f}K"
        return str(total)

    def on_lichess_explorer_finished(self, data):
        self._clear_book_rows()

        for move in data.get("moves", []):
            san = move.get("san")
            white_wins = move.get("white", 0)
            draws = move.get("draws", 0)
            black_wins = move.get("black", 0)
            total = white_wins + draws + black_wins
            if total == 0:
                continue

            w_pct = int(white_wins / total * 100)
            d_pct = int(draws / total * 100)
            b_pct = 100 - w_pct - d_pct
            stats = (w_pct, d_pct, b_pct, self._format_count(total))

            piece_symbol = None
            try:
                move_obj = self.board_widget.board.parse_san(san)
                piece = self.board_widget.board.piece_at(move_obj.from_square)
                if piece:
                    piece_symbol = piece.symbol()
            except Exception:
                pass

            row_widget = self._create_book_row_widget(
                san, None, piece_symbol, stats=stats
            )
            self.book_layout.addWidget(row_widget)
            self._book_row_widgets.append(row_widget)

        self._current_book_count = len(self._book_row_widgets)
        self._update_book_toggle()
        self.lichess_attribution.setVisible(self._current_book_count > 0)
        self._finalize_book_layout()
        self.board_widget.draw_interactive_overlays()
