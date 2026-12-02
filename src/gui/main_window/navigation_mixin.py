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
    PAGE_ANALYSIS,
    PAGE_EXPLORER,
    PAGE_NAMES,
    REPLAY_INTERVAL_MS,
)
from src.gui.components import TEXT_INPUT_TYPES, Select
from src.gui.utils.clock import compute_clock_times
from src.gui.utils.shortcut_manager import ShortcutManager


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
        if index == 3:
            self._ensure_metrics_view()
        self.stack.setCurrentIndex(index)
        # Rebuild a page that was hidden during the last theme switch before
        # its navigation hooks run (analysis has no load hook of its own).
        if hasattr(self, "_flush_theme_refresh"):
            self._flush_theme_refresh(index)
        if index == 2 and hasattr(self, "history_view"):
            analyzing_id = (
                self.current_game.game_id
                if self.analysis_controller.is_running and self.current_game
                else None
            )
            self.history_view.set_analyzing_game_id(analyzing_id)
            self.history_view.load_history()
        if (
            index == 3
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

    def explore_current_position(self):
        """Switches to the Explorer tab and loads the current board position."""
        if not self.current_game:
            self._set_status("Load a game first before exploring", "warning")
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

    def _setup_shortcuts(self):
        sm = ShortcutManager(self)
        self.shortcut_manager = sm

        # File / analysis
        sm.register(
            "open_game",
            "Open / load game",
            "Ctrl+O",
            lambda: QTimer.singleShot(0, lambda: self.game_loading_controller.open_load_dialog(0)),
            category="File",
        )
        sm.register(
            "paste_game", "Paste PGN from clipboard", "Ctrl+V", self._handle_paste, category="File"
        )
        # Ctrl+A triggers analysis only when not typing inside a text field
        sm.register(
            "analyze", "Analyze game", "Ctrl+A", self._handle_analyze_shortcut, category="Analysis"
        )

        # Navigation
        sm.register(
            "nav_prev", "Previous move", ("Left", "K"), self._nav_prev, category="Navigation"
        )
        sm.register("nav_next", "Next move", ("Right", "J"), self._nav_next, category="Navigation")
        sm.register(
            "nav_first", "First move", ("Home", "Down"), self._nav_first, category="Navigation"
        )
        sm.register("nav_last", "Last move", ("End", "Up"), self._nav_last, category="Navigation")
        sm.register(
            "nav_next_critical",
            "Next mistake / blunder / miss",
            ("N", "Shift+Right"),
            lambda: self._nav_critical(1),
            category="Navigation",
        )
        sm.register(
            "nav_prev_critical",
            "Previous mistake / blunder / miss",
            ("P", "Shift+Left"),
            lambda: self._nav_critical(-1),
            category="Navigation",
        )

        # Board
        sm.register("flip_board", "Flip board", "F", self._handle_flip_shortcut, category="Board")
        sm.register(
            "toggle_replay",
            "Play / pause auto-replay",
            "Space",
            self._toggle_replay,
            category="Board",
        )

        # Variation mode
        sm.register(
            "prev_branch",
            "Previous sibling branch",
            "Alt+Up",
            lambda: self._cycle_variation_branch(-1),
            category="Variations",
        )
        sm.register(
            "next_branch",
            "Next sibling branch",
            "Alt+Down",
            lambda: self._cycle_variation_branch(1),
            category="Variations",
        )
        sm.register(
            "escape",
            "Exit variation / leave Explorer",
            "Escape",
            self._on_escape,
            category="Variations",
        )

        # Pages
        for index, name in enumerate(PAGE_NAMES):
            sm.register(
                f"page_{name.lower()}",
                f"Go to {name}",
                str(index + 1),
                lambda i=index: self._go_to_page(i),
                category="Pages",
            )

        # Help
        sm.register("start_tour", "Start page tour", "Ctrl+T", self.start_tour, category="Help")

        self._replay_timer = QTimer(self)
        self._replay_timer.setInterval(REPLAY_INTERVAL_MS)
        self._replay_timer.timeout.connect(self._replay_tick)

        shortcut_card = self.settings_view.shortcut_settings
        sm.bindings_changed.connect(lambda: shortcut_card.set_bindings(sm.get_bindings()))
        shortcut_card.preset_changed.connect(sm.apply_preset)
        sm.apply_preset(self.config_manager.shortcut_preset)

    def _go_to_page(self, index: int):
        self.sidebar.set_active(index)
        self.switch_page(index)

    def _variation_active(self) -> bool:
        variation = getattr(self, "variation", None)
        return variation is not None and variation.is_active

    def _nav_critical(self, step: int):
        """Jump to the nearest mistake/blunder/miss in the given direction (1 or -1)."""
        if self.stack.currentIndex() == PAGE_EXPLORER or not self.current_game:
            return
        moves = self.current_game.moves
        if not any(m.classification for m in moves):
            self._set_status("Analyze the game first to jump between mistakes", "warning")
            return
        idx = find_critical_move(
            moves, self.board_widget.current_move_index, step, CRITICAL_CLASSIFICATIONS
        )
        if idx is None:
            direction = "after" if step > 0 else "before"
            self._set_status(f"No mistakes, blunders or misses {direction} this move", "info")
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
            self._set_status("Exit the variation (Esc) to replay the game", "info")
            return

        # Replay owns the board while it runs; following the analysis would
        # fight it for the selection every time a new move arrives.
        self.analysis_controller._set_analysis_follow(False)

        # Restart from the beginning when the game is already at its last move.
        if self.board_widget.current_move_index >= len(game.moves) - 1:
            self.on_move_selected(-1, manual=False)
        self._replay_timer.start()
        self._set_replay_button_state(True)
        self._set_status("Auto-replay started (Space to pause)", "info")

    def _stop_replay(self):
        was_active = self._replay_timer.isActive()
        if was_active:
            self._replay_timer.stop()
            self._set_status("Auto-replay paused", "info")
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

    def _cycle_variation_branch(self, direction: int) -> None:
        if self._editing_text():
            return
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
            variation.cycle_sibling(direction)

    def _on_escape(self):
        """Esc leaves a variation, or the Explorer page; otherwise it is ignored."""
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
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
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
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
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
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
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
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
        variation = getattr(self, "variation", None)
        if variation is not None and variation.is_active:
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
                san = move.san
                if "#" in san or "mate" in san.lower():
                    self.resource_manager.play_sound("game_end")
                elif "+" in san:
                    self.resource_manager.play_sound("check")
                elif "x" in san:
                    self.resource_manager.play_sound("capture")
                elif "O-O" in san:
                    self.resource_manager.play_sound("castle")
                else:
                    self.resource_manager.play_sound("move")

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
