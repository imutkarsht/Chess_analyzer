from PyQt6 import sip
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QAbstractButton,
    QApplication,
)

from src.backend.analysis.navigation import find_critical_move
from src.backend.storage.pgn_parser import looks_like_pgn
from src.constants import (
    CRITICAL_CLASSIFICATIONS,
    DEFAULT_UI_TEXT_SCALE,
    PAGE_ANALYSIS,
    PAGE_EXPLORER,
    PAGE_NAMES,
    REPLAY_INTERVAL_MS,
    UI_TEXT_SCALE_PRESETS,
)
from src.gui.analysis.captured import side_turn_is_white
from src.gui.components import TEXT_INPUT_TYPES, Select
from src.gui.theme import ThemeManager
from src.gui.utils.clock import compute_clock_times
from src.gui.utils.shortcut_manager import ShortcutManager
from src.i18n import tr


class NavigationMixin:
    """Page switching, board move navigation, shortcuts, clipboard paste, and keyboard routing."""

    def switch_page(self, index: int, *, user_initiated: bool = False) -> None:
        QTimer.singleShot(
            0,
            lambda idx=index, user=user_initiated: self._do_switch_page(
                idx, user_initiated=user
            ),
        )

    def _do_switch_page(self, index: int, *, user_initiated: bool = False) -> None:
        if sip.isdeleted(self):
            return
        from src.constants import PAGE_PLAY

        previous_index = self.stack.currentIndex()
        if previous_index == PAGE_PLAY and index != PAGE_PLAY:
            play_view = getattr(self, "_play_view", None)
            if play_view is not None:
                play_view.on_page_hidden()

        metrics_created = False
        if index == 3:
            metrics_created = self._ensure_metrics_view()
        elif index == 4:
            self._ensure_settings_view()
        elif index == PAGE_PLAY:
            self._ensure_play_view()
        # Flush hidden-page theme styles before revealing the page so
        # crossfade snapshots, showEvent, and item sizeHints see live QSS.
        if hasattr(self, "_flush_theme_refresh"):
            self._flush_theme_refresh(index)
        self.stack.setCurrentIndex(index)
        if index == PAGE_PLAY:
            play_view = getattr(self, "_play_view", None)
            if play_view is not None:
                play_view.on_page_shown()
        if index == 2 and hasattr(self, "history_view"):
            analyzing_id = (
                self.current_game.game_id
                if self.analysis_controller.is_running and self.current_game
                else None
            )
            self.history_view.set_analyzing_game_id(analyzing_id)
            self.history_view.refresh_if_needed()
        if (
            index == 3
            and not metrics_created
            and self.metrics_view is not None
            and self.metrics_view.needs_refresh
        ):
            self.metrics_view.refresh()
        if hasattr(self, "_on_tour_page_changed"):
            self._on_tour_page_changed(index, user_initiated=user_initiated)

    def on_history_changed(self, *_):
        if self.metrics_view is not None:
            self.metrics_view.mark_dirty()
            if self.stack.currentIndex() == 3:
                self.metrics_view.refresh(force=True)
        play_view = getattr(self, "_play_view", None)
        if play_view is not None:
            play_view.invalidate_puzzle_cache()
            play_view._refresh_engine_record()
        else:
            from src.backend.play.progress_store import PlayProgressStore

            PlayProgressStore().invalidate_puzzle_index()

    def explore_current_position(self):
        """Switches to the Explorer tab and loads the current board position."""
        if not self.current_game:
            self._set_status(tr("status.nav.load_before_explore"), "warning")
            return
        if hasattr(self, "variation") and self.variation.is_active:
            self.variation.exit()
        if hasattr(self, "board_widget"):
            self.sidebar.set_active(1)
            self.switch_page(1)

            moves = self.current_game.moves if self.current_game else None
            self.explorer_view.load_board_state(
                self.board_widget.board,
                moves,
                chess960=self.current_game.metadata.chess960,
                starting_fen=self.current_game.metadata.starting_fen,
                move_index=self.board_widget.current_move_index,
            )

    def play_current_position(self) -> None:
        """Open Play & Learn Setup pre-loaded with the Analysis board position."""
        from src.backend.play import PositionSource
        from src.constants import PAGE_PLAY

        if not hasattr(self, "board_widget"):
            return
        fen = self.board_widget.board.fen()
        chess960 = bool(getattr(self.board_widget, "is_chess960", False))
        self.sidebar.set_active(PAGE_PLAY)
        self.switch_page(PAGE_PLAY)
        self._ensure_play_view().load_handoff_position(
            fen, source=PositionSource.ANALYSIS, chess960=chess960
        )

    def play_position_from_explorer(self, fen: str, chess960: bool = False) -> None:
        """Open Play & Learn Setup pre-loaded with the Explorer board position."""
        from src.backend.play import PositionSource
        from src.constants import PAGE_PLAY

        self.sidebar.set_active(PAGE_PLAY)
        self.switch_page(PAGE_PLAY)
        self._ensure_play_view().load_handoff_position(
            fen, source=PositionSource.EXPLORER, chess960=chess960
        )

    def retry_game_mistakes(self, game_id: str) -> None:
        """Open Retry Mistakes scoped to a specific analyzed game."""
        from src.constants import PAGE_PLAY

        if not game_id:
            return
        self.sidebar.set_active(PAGE_PLAY)
        self.switch_page(PAGE_PLAY)
        self._ensure_play_view().open_retry_mistakes(game_id=game_id)

    def retry_current_game_mistakes(self) -> None:
        """Open Retry Mistakes for the currently loaded Analysis game."""
        game = getattr(self, "current_game", None)
        game_id = getattr(game, "game_id", None) if game is not None else None
        if not game_id:
            return
        if getattr(game, "status", "not_started") != "completed":
            self.show_toast(tr("play.retry.empty.no_analyzed.title"), "warning")
            return
        self.retry_game_mistakes(str(game_id))

    def _setup_shortcuts(self):
        sm = ShortcutManager(self)
        self.shortcut_manager = sm

        # File / analysis
        sm.register(
            "open_game",
            tr("shortcut.open_game"),
            "Ctrl+O",
            lambda: QTimer.singleShot(0, lambda: self.game_loading_controller.open_load_dialog(0)),
            category="File",
        )
        sm.register(
            "paste_game",
            tr("shortcut.paste_game"),
            "Ctrl+V",
            self._handle_paste,
            category="File",
        )
        # Ctrl+A triggers analysis only when not typing inside a text field
        sm.register(
            "analyze",
            tr("shortcut.analyze"),
            "Ctrl+A",
            self._handle_analyze_shortcut,
            category="Analysis",
        )

        # Navigation
        sm.register(
            "nav_prev",
            tr("shortcut.nav_prev"),
            ("Left", "K"),
            self._nav_prev,
            category="Navigation",
        )
        sm.register(
            "nav_next",
            tr("shortcut.nav_next"),
            ("Right", "J"),
            self._nav_next,
            category="Navigation",
        )
        sm.register(
            "nav_first",
            tr("shortcut.nav_first"),
            ("Home", "Down"),
            self._nav_first,
            category="Navigation",
        )
        sm.register(
            "nav_last",
            tr("shortcut.nav_last"),
            ("End", "Up"),
            self._nav_last,
            category="Navigation",
        )
        sm.register(
            "nav_next_critical",
            tr("shortcut.nav_next_critical"),
            ("N", "Shift+Right"),
            lambda: self._nav_critical(1),
            category="Navigation",
        )
        sm.register(
            "nav_prev_critical",
            tr("shortcut.nav_prev_critical"),
            ("P", "Shift+Left"),
            lambda: self._nav_critical(-1),
            category="Navigation",
        )

        # Board
        sm.register(
            "flip_board",
            tr("shortcut.flip_board"),
            "F",
            self._handle_flip_shortcut,
            category="Board",
        )
        sm.register(
            "toggle_replay",
            tr("shortcut.toggle_replay"),
            "Space",
            self._toggle_replay,
            category="Board",
        )

        # Variation mode
        sm.register(
            "prev_branch",
            tr("shortcut.prev_branch"),
            "Alt+Up",
            lambda: self._cycle_variation_branch(-1),
            category="Variations",
        )
        sm.register(
            "next_branch",
            tr("shortcut.next_branch"),
            "Alt+Down",
            lambda: self._cycle_variation_branch(1),
            category="Variations",
        )
        sm.register(
            "escape",
            tr("shortcut.escape"),
            "Escape",
            self._on_escape,
            category="Variations",
        )

        # Pages
        page_label_fns = (
            lambda: tr("shortcut.page_analyze"),
            lambda: tr("shortcut.page_explore"),
            lambda: tr("shortcut.page_history"),
            lambda: tr("shortcut.page_metrics"),
            lambda: tr("shortcut.page_settings"),
            lambda: tr("shortcut.page_play"),
        )
        for index, (name, label_fn) in enumerate(zip(PAGE_NAMES, page_label_fns, strict=True)):
            sm.register(
                f"page_{name.lower()}",
                label_fn(),
                str(index + 1),
                lambda i=index: self._go_to_page(i),
                category="Pages",
            )

        # Help
        sm.register(
            "start_tour",
            tr("shortcut.start_tour"),
            "Ctrl+T",
            self.start_tour,
            category="Help",
        )

        # Display / Accessibility
        sm.register(
            "text_scale_increase",
            tr("shortcut.text_scale_increase"),
            ("Ctrl+=", "Ctrl++"),
            lambda: self._step_text_scale(1),
            category="General",
        )
        sm.register(
            "text_scale_decrease",
            tr("shortcut.text_scale_decrease"),
            "Ctrl+-",
            lambda: self._step_text_scale(-1),
            category="General",
        )
        sm.register(
            "text_scale_reset",
            tr("shortcut.text_scale_reset"),
            "Ctrl+0",
            self._reset_text_scale,
            category="General",
        )

        self._replay_timer = QTimer(self)
        self._replay_timer.setInterval(REPLAY_INTERVAL_MS)
        self._replay_timer.timeout.connect(self._replay_tick)

        sm.apply_preset(self.config_manager.shortcut_preset)
        if self._settings_view is not None:
            self._wire_shortcut_card(self._settings_view)

    def _wire_shortcut_card(self, settings_view) -> None:
        """Connect the lazily built settings shortcut card to the manager."""
        if getattr(self, "_shortcut_card_wired", False):
            return
        self._shortcut_card_wired = True
        sm = self.shortcut_manager
        shortcut_card = settings_view.shortcut_settings
        sm.bindings_changed.connect(lambda: shortcut_card.set_bindings(sm.get_bindings()))
        shortcut_card.preset_changed.connect(sm.apply_preset)
        shortcut_card.set_bindings(sm.get_bindings())

    def _go_to_page(self, index: int):
        self.sidebar.set_active(index)
        self.switch_page(index)

    def _step_text_scale(self, direction: int) -> None:
        """Step UI text size to the adjacent preset and persist it live."""
        current_pct = str(
            getattr(self.config_manager, "ui_text_scale", DEFAULT_UI_TEXT_SCALE)
        )
        try:
            idx = UI_TEXT_SCALE_PRESETS.index(current_pct)
        except ValueError:
            idx = UI_TEXT_SCALE_PRESETS.index(DEFAULT_UI_TEXT_SCALE)
        next_idx = max(0, min(len(UI_TEXT_SCALE_PRESETS) - 1, idx + direction))
        target_pct = UI_TEXT_SCALE_PRESETS[next_idx]
        if next_idx != idx or str(round(ThemeManager.text_scale() * 100)) != target_pct:
            self._apply_text_scale_preset(target_pct)

    def _reset_text_scale(self) -> None:
        """Reset UI text size to the 100% default preset."""
        self._apply_text_scale_preset(DEFAULT_UI_TEXT_SCALE)

    def _apply_text_scale_preset(self, preset: str) -> None:
        self.config_manager.set("ui_text_scale", preset)
        ThemeManager.set_text_scale(int(preset) / 100.0)
        if hasattr(self, "show_toast"):
            self.show_toast(tr("toast.text_scale.changed", percent=preset), "info")

    def _variation_active(self) -> bool:
        variation = getattr(self, "variation", None)
        return variation is not None and variation.is_active

    def _nav_critical(self, step: int):
        """Jump to the nearest mistake/blunder/miss in the given direction (1 or -1)."""
        if self.stack.currentIndex() == PAGE_EXPLORER or not self.current_game:
            return
        moves = self.current_game.moves
        if not any(m.classification for m in moves):
            self._set_status(tr("status.nav.analyze_before_mistakes"), "warning")
            return
        idx = find_critical_move(
            moves, self.board_widget.current_move_index, step, CRITICAL_CLASSIFICATIONS
        )
        if idx is None:
            message = (
                tr("status.nav.no_mistakes_after")
                if step > 0
                else tr("status.nav.no_mistakes_before")
            )
            self._set_status(message, "info")
            return
        self.on_move_selected(idx)

    def _toggle_replay(self):
        """Space/button: start or pause stepping through the main line."""
        if self._replay_timer.isActive():
            self._stop_replay()
            return

        game = self.current_game
        if self.stack.currentIndex() != PAGE_ANALYSIS or not game or not game.moves:
            # Nothing to replay: give Space back to a focused button/combo,
            # since the window-level shortcut swallows it before they see it.
            focus_widget = QApplication.focusWidget()
            if isinstance(focus_widget, QAbstractButton):
                focus_widget.animateClick()
            elif isinstance(focus_widget, Select):
                focus_widget.showPopup()
            return
        if self._variation_active():
            self._stop_coach_line_autoplay()
            self._set_status(tr("status.nav.exit_variation_to_replay"), "info")
            return

        # Replay owns the board while it runs; following the analysis would
        # fight it for the selection every time a new move arrives.
        self.analysis_controller._set_analysis_follow(False)

        # Restart from the beginning when the game is already at its last move.
        if self.board_widget.current_move_index >= len(game.moves) - 1:
            self.on_move_selected(-1, manual=False)
        self._replay_timer.start()
        self._set_replay_button_state(True)
        self._set_status(tr("status.nav.replay_started"), "info")

    def _stop_replay(self):
        was_active = self._replay_timer.isActive()
        if was_active:
            self._replay_timer.stop()
            self._set_status(tr("status.nav.replay_paused"), "info")
        self._set_replay_button_state(False)

    def _set_replay_button_state(self, active: bool) -> None:
        controls = getattr(self, "controls", None)
        if controls is not None and hasattr(controls, "set_replay_active"):
            controls.set_replay_active(active)

    def _replay_tick(self):
        game = self.current_game
        if (
            self.stack.currentIndex() != PAGE_ANALYSIS
            or not game
            or self._variation_active()
            or self.board_widget.current_move_index >= len(game.moves) - 1
        ):
            self._stop_replay()
            return
        # Replay steps are programmatic: they must not count as manual
        # navigation and stop the timer that produced them.
        self._replay_advancing = True
        try:
            self._nav_next()
        finally:
            self._replay_advancing = False

    def _on_board_wheel(self, direction: int) -> None:
        """Navigate the analysis game from a vertical board scroll."""
        if self.stack.currentIndex() != PAGE_ANALYSIS or not self.current_game:
            return
        self._stop_replay()
        if direction < 0:
            self._nav_prev()
        elif direction > 0:
            self._nav_next()

    def _on_manual_navigation(self) -> None:
        """A user-chosen move wins over replay and analysis follow."""
        if getattr(self, "_replay_advancing", False):
            return
        self._stop_replay()
        self.analysis_controller._set_analysis_follow(False)

    @staticmethod
    def _editing_text() -> bool:
        return isinstance(QApplication.focusWidget(), TEXT_INPUT_TYPES)

    def _nav_shortcut_blocked(self) -> bool:
        """Skip global arrow/Home/End shortcuts inside inputs, lists, popups, or Play."""
        from src.constants import PAGE_PLAY

        stack = getattr(self, "stack", None)
        if stack is not None and stack.currentIndex() == PAGE_PLAY:
            return True
        if QApplication.activePopupWidget() is not None:
            return True
        if self._editing_text():
            return True
        from PyQt6.QtWidgets import QAbstractItemView, QComboBox

        focus_widget = QApplication.focusWidget()
        return isinstance(focus_widget, (QAbstractItemView, QComboBox))

    def _active_variation(self):
        if getattr(self, "stack", None) is not None and self.stack.currentIndex() == PAGE_EXPLORER:
            variation = getattr(getattr(self, "explorer_view", None), "variation", None)
        else:
            variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            return variation
        return None

    def _cycle_variation_branch(self, direction: int) -> None:
        if self._editing_text():
            return
        variation = self._active_variation()
        if variation is not None:
            variation.cycle_sibling(direction)

    def _on_escape(self):
        """Esc leaves a variation, or the Explorer page; otherwise it is ignored."""
        variation = self._active_variation()
        if variation is not None:
            variation.exit()
            return
        if getattr(self, "stack", None) is not None and self.stack.currentIndex() == PAGE_EXPLORER:
            # The Explorer page is reached via "Explore from here"; Esc returns.
            self._go_to_page(PAGE_ANALYSIS)

    def _handle_analyze_shortcut(self):
        """Handle Ctrl+A shortcut without hijacking select-all in editable fields."""
        focus_widget = QApplication.focusWidget()
        if isinstance(focus_widget, TEXT_INPUT_TYPES):
            focus_widget.selectAll()
            return
        self.analysis_controller.start_analysis()

    def _handle_flip_shortcut(self):
        if self._editing_text():
            return
        if getattr(self, "stack", None) is not None and self.stack.currentIndex() == 1:
            self.explorer_view._flip_board()
            return
        self.flip_board()

    def _handle_paste(self):
        focus_widget = QApplication.focusWidget()
        if isinstance(focus_widget, TEXT_INPUT_TYPES):
            focus_widget.paste()
            return

        text = QApplication.clipboard().text().strip()
        if looks_like_pgn(text):
            QTimer.singleShot(0, lambda: self.game_loading_controller.open_load_dialog(initial_source=1, initial_text=text))

    def _nav_prev(self):
        if self._nav_shortcut_blocked():
            return
        variation = self._active_variation()
        if variation is not None:
            self._stop_coach_line_autoplay()
            variation.undo()
            return

        if self.stack.currentIndex() == 1:
            self.explorer_view.move_controls.prev_clicked.emit()
            return

        if not self.current_game:
            return
        idx = max(-1, self.board_widget.current_move_index - 1)
        if idx != self.board_widget.current_move_index:
            self.on_move_selected(idx)

    def _nav_next(self):
        if self._nav_shortcut_blocked():
            return
        variation = self._active_variation()
        if variation is not None:
            self._stop_coach_line_autoplay()
            variation.forward()
            return

        if self.stack.currentIndex() == 1:
            self.explorer_view.move_controls.next_clicked.emit()
            return

        if not self.current_game:
            return
        idx = min(len(self.current_game.moves) - 1, self.board_widget.current_move_index + 1)
        if idx != self.board_widget.current_move_index:
            self.on_move_selected(idx)

    def _nav_last(self):
        if self._nav_shortcut_blocked():
            return
        variation = self._active_variation()
        if variation is not None:
            self._stop_coach_line_autoplay()
            variation.go_to_end()
            return

        if self.stack.currentIndex() == 1:
            self.explorer_view.move_controls.last_clicked.emit()
            return

        if not self.current_game:
            return
        idx = len(self.current_game.moves) - 1
        if idx != self.board_widget.current_move_index:
            self.on_move_selected(idx)

    def _nav_first(self):
        if self._nav_shortcut_blocked():
            return
        variation = self._active_variation()
        if variation is not None:
            self._stop_coach_line_autoplay()
            variation.go_to_start()
            return

        if self.stack.currentIndex() == 1:
            self.explorer_view.move_controls.first_clicked.emit()
            return

        if not self.current_game:
            return
        if self.board_widget.current_move_index != -1:
            self.on_move_selected(-1)

    def go_first(self):
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            variation.go_to_start()
            return
        if self.current_game:
            self.on_move_selected(-1)

    def go_prev(self):
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            variation.undo()
            return
        if self.current_game:
            current = self.board_widget.current_move_index
            new_index = max(-1, current - 1)
            self.on_move_selected(new_index)

    def go_next(self):
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            variation.forward()
            return
        if self.current_game:
            current = self.board_widget.current_move_index
            total = len(self.current_game.moves)
            new_index = min(total - 1, current + 1)
            self.on_move_selected(new_index)

    def go_last(self):
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            variation.go_to_end()
            return
        if self.current_game:
            total = len(self.current_game.moves)
            self.on_move_selected(total - 1)

    def flip_board(self):
        self.board_widget.flip_board()
        self._position_captured_pieces()

    def _position_captured_pieces(self):
        """Keep one captured-pieces card on each side of the board."""
        self.board_panel.set_flipped(self.board_widget.is_flipped)

    def _sync_board_chrome_widths(self, side: int) -> None:
        """Keep the matchup header and controls anchored to the board width."""
        if side <= 0:
            return
        if hasattr(self, "board_game_header"):
            self.board_game_header.setFixedWidth(side)
        if hasattr(self, "controls"):
            self.controls.setFixedWidth(side)

    def _update_captured_and_clocks(self, index: int) -> None:
        """Refresh the material and clock rows for the displayed position."""
        if not self.current_game:
            return
        moves = self.current_game.moves
        fen = None
        if 0 <= index < len(moves):
            if index + 1 < len(moves):
                fen = moves[index + 1].fen_before
            elif hasattr(self.board_widget, "board"):
                fen = self.board_widget.board.fen()

        self.captured_white.update_captured(fen)
        self.captured_black.update_captured(fen)
        turn_fen = fen if fen is not None else (moves[0].fen_before if moves else None)
        white_turn = side_turn_is_white(turn_fen)
        self.captured_white.set_active_turn(white_turn)
        self.captured_black.set_active_turn(not white_turn)
        white_time, black_time = compute_clock_times(
            moves,
            index,
            termination_mode=getattr(
                self.current_game.metadata, "termination_mode", None
            ),
        )
        self.captured_white.update_clock(white_time)
        self.captured_black.update_clock(black_time)

    def on_move_selected(self, index, silent: bool = False, *, manual: bool = True):
        # Any game navigation abandons an open variation first.
        self._exit_variation()
        if manual:
            self._on_manual_navigation()

        self.board_widget.set_position(index)
        if hasattr(self, "_sync_board_interactivity"):
            self._sync_board_interactivity()
        self.move_list_panel.select_move(index)
        self.move_changed.emit(index)

        if (
            hasattr(self, "analysis_panel")
            and getattr(self.analysis_panel, "graph_widget", None) is not None
        ):
            self.analysis_panel.graph_widget.set_current_move(index)

        if hasattr(self, "analysis_panel"):
            # Coach tab: deterministic facts for the newly selected move (no network).
            self.analysis_panel.set_selected_move(index)

        if self.current_game:
            self._update_captured_and_clocks(index)
            moves = self.current_game.moves

            if 0 <= index < len(moves) and not silent:
                move = moves[index]
                # One cue per move: the unified resolver picks the single
                # most newsworthy event (mate > coaching > promotion > ...).
                self.resource_manager.play_selected_move_sound(
                    move.fen_before,
                    move.san,
                    classification=getattr(move, "classification", None),
                )

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F1 or (event.key() == Qt.Key.Key_Question):
            self.show_shortcuts_help()
            return

        if (
            event.key() == Qt.Key.Key_Slash
            and event.modifiers() == Qt.KeyboardModifier.ShiftModifier
        ):
            self.show_shortcuts_help()
            return

        super().keyPressEvent(event)

    def show_shortcuts_help(self):
        """Show the keyboard shortcuts help as an in-window overlay."""
        from src.gui.dialogs.shortcut_help_dialog import open_shortcut_help_overlay
        open_shortcut_help_overlay(self)
