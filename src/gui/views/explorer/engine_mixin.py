"""Live engine lines, eval status and move classification for the explorer."""

import chess

from src.backend.analysis.chess_utils import position_key
from src.gui.styles import Styles
from src.i18n import tr
from src.utils.logger import logger


class ExplorerEngineMixin:
    """Drives the shared engine session and forwards classification UI state."""

    # ------------------------------------------------------------------
    # Engine panel
    # ------------------------------------------------------------------

    def _refresh_engine(self, fen):
        """Request live lines for ``fen``, or clear the panel when disabled.

        The shared session owns the sequence counter, so any result that
        arrives for a position we already left is discarded for us.
        """
        if self._analysis_locked:
            self.session.pause()
            return
        if self.chk_engine.isChecked():
            self.lines_widget.set_empty_text(tr("explorer.engine.analyzing_position"))
            self.session.request(fen, chess960=self.is_chess960, emit_empty=True)
            return
        self.session.clear(emit=False)
        self._clear_engine_panel()

    def _clear_engine_panel(self) -> None:
        self.lines_widget.set_empty_text(tr("explorer.engine.enable_hint"))
        self.lines_widget.clear()
        self.board_widget.set_best_move(None)
        self.board_widget.eval_bar.set_eval(0.0, None)

    def on_engine_toggled(self, enabled):
        if self._analysis_locked:
            self.chk_engine.blockSignals(True)
            self.chk_engine.setChecked(not enabled)
            self.chk_engine.blockSignals(False)
            return
        self.lines_widget.setVisible(enabled)
        self.session.set_enabled(enabled)
        if enabled:
            self._refresh_engine(self.board_widget.board.fen())
            return
        self._clear_engine_panel()

    def on_legal_moves_toggled(self, checked):
        self.board_widget.set_show_legal_moves(checked)

    def _set_engine_status(self, text: str, color: str) -> None:
        self.engine_status_label.setText(text)
        if color == Styles.COLOR_ENGINE_BUSY:
            self.engine_status_label.set_tone("engine_busy")
        elif color == Styles.COLOR_ENGINE_READY:
            self.engine_status_label.set_tone("engine_ready")
        else:
            self.engine_status_label.set_tone("muted")

    def _restore_engine_status(self) -> None:
        """Return the status pill to the shared session's current state."""
        state = getattr(self.session, "state", "ready")
        if state == "thinking":
            self._set_engine_status(tr("explorer.engine.status_analyzing"), Styles.COLOR_ENGINE_BUSY)
        elif state == "error":
            self._set_engine_status(tr("explorer.engine.status_error"), Styles.COLOR_ENGINE_BUSY)
        else:
            self._set_engine_status(tr("explorer.engine.status_ready"), Styles.COLOR_ENGINE_READY)

    def _on_engine_state(self, state):
        """Map the shared session's lifecycle to the status pill."""
        if state == "thinking":
            self._set_engine_status(tr("explorer.engine.status_analyzing"), Styles.COLOR_ENGINE_BUSY)
        elif state == "error":
            self._set_engine_status(tr("explorer.engine.status_error"), Styles.COLOR_ENGINE_BUSY)
        else:
            self._set_engine_status(tr("explorer.engine.status_ready"), Styles.COLOR_ENGINE_READY)

    def _on_engine_error(self, message):
        logger.warning("Explorer live engine error: %s", message)

    # ------------------------------------------------------------------
    # Classification
    # ------------------------------------------------------------------
    def _is_book_move(self, node_id, uci, fen_before, *, chess960=None):
        """Check if a move (by UCI) is a book move at the given node.

        Checks both the SQLite opening DB and the Polyglot book.
        """
        try:
            board = chess.Board(
                fen_before,
                chess960=self.is_chess960 if chess960 is None else chess960,
            )
        except ValueError:
            return False

        if node_id is not None:
            try:
                for candidate_san in self.opening_db.get_children(node_id):
                    if board.parse_san(candidate_san).uci() == uci:
                        return True
            except Exception as e:
                logger.warning(f"Error checking SQLite book move: {e}")

        service = getattr(self, "polyglot_service", None)
        if service is not None:
            try:
                active = self._active_book_id()
                if active and active not in {book.id for book in service.books}:
                    active = ""
                probe = service.probe(board, book_id=active or None)
                if any(entry.move.uci() == uci for entry in probe.entries):
                    return True
            except (OSError, ValueError, RuntimeError) as e:
                logger.warning(f"Error checking polyglot book move: {e}")

        return False

    def _classification_book_check(
        self, fen_before: str, uci: str, chess960: bool
    ) -> bool:
        node_id = self.opening_db.get_node_by_fen(position_key(fen_before))
        return self._is_book_move(
            node_id, uci, fen_before, chess960=chess960
        )

    def _enqueue_classifications(self) -> None:
        if not hasattr(self, "classifier"):
            return
        labels = [
            entry.classification for entry in self.move_list_view.entries
        ]
        self.classifier.enqueue_all(
            self.move_history, labels, self.is_chess960
        )

    def on_classify_toggled(self, checked):
        self.classify_enabled = bool(checked)
        if not hasattr(self, "classifier"):
            return
        self.classifier.set_enabled(self.classify_enabled)
        if self.classify_enabled:
            self._enqueue_classifications()

    def _on_move_classified(self, index: int, classification: str) -> None:
        if not 0 <= index < len(self.move_list_view.entries):
            return
        self.move_list_view.set_classification(index, classification)
        if self.move_list_view.current_index == index:
            self.board_widget.set_last_move_classification(classification)

    def _on_move_pending(self, index: int, pending: bool) -> None:
        if not 0 <= index < len(self.move_list_view.entries):
            return
        if pending:
            entry = self.move_list_view.entries[index]
            if not entry.classification:
                self.move_list_view.set_pending(index, True)
            return
        self.move_list_view.clear_pending(index)

    def _on_classification_error(self, message: str) -> None:
        logger.warning("Explorer classification error: %s", message)

    def _on_lines_changed(self, lines):
        """Render White-perspective lines and update the eval bar.

        ``EngineLine`` scores are already White perspective, so no
        side-to-move conversion happens here (doing it twice was what made
        the eval bar flip when Black was to move).
        """
        self.lines_widget.set_lines(lines)
        if hasattr(self, "lines_updated"):
            lines_fen = getattr(self.session, "current_fen", None) or self.board_widget.board.fen()
            self.lines_updated.emit(lines, lines_fen)
        if not lines:
            self.board_widget.set_best_move(None)
            return

        best = lines[0]
        if best.first_move:
            self.board_widget.set_best_move(best.first_move)

        if best.cp is None and best.mate is None:
            return

        self.board_widget.eval_bar.set_eval(best.cp, best.mate)
