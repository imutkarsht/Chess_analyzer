# SPDX-License-Identifier: GPL-3.0-only
"""Polyglot book inspector panel, overlay launcher, and dialog fallback."""

from __future__ import annotations

from pathlib import Path

import chess
import chess.polyglot
from PyQt6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.polyglot_library import (
    BookScanStats,
    PolyglotBookService,
    make_book_descriptor,
)
from src.gui.components import (
    BookWeightBar,
    Button,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Label,
    OverlayManager,
    ProgressBar,
    ProgressBarVariant,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.i18n import tr, trn
from src.utils.format_utils import format_bytes
from src.utils.logger import logger
from src.workers.polyglot_worker import PolyglotBookStatsWorker


class BookInspectorPanel(QWidget):
    """Inspect metadata, moves, and optional whole-book statistics."""

    def __init__(
        self,
        book_name: str,
        book_path: str,
        *,
        board: chess.Board | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._path = book_path
        self._board = board.copy(stack=False) if board is not None else chess.Board()
        self._worker: PolyglotBookStatsWorker | None = None
        self._descriptor = make_book_descriptor(book_name, book_path)
        self._service = PolyglotBookService([self._descriptor])

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        self.path_label = Label(
            str(Path(book_path)),
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
            wrap=True,
        )
        root.addWidget(self.path_label)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(0, 0, 0, 0)
        meta_row.setSpacing(6)
        records = self._service.record_count(self._descriptor.id)
        try:
            size = format_bytes(Path(book_path).stat().st_size)
        except OSError:
            size = tr("dialog.book_inspector.file_missing")
        meta_row.addWidget(
            StatusBadge(
                trn(
                    "dialog.book_inspector.records_badge",
                    records,
                    count=f"{records:,}",
                )
                if records is not None
                else tr("dialog.book_inspector.unreadable"),
                "neutral",
                variant="outline",
            )
        )
        meta_row.addWidget(
            StatusBadge(size, "neutral", variant="outline")
        )
        meta_row.addWidget(
            StatusBadge(tr("dialog.book_inspector.format_badge"), "accent", variant="tonal")
        )
        meta_row.addStretch(1)
        root.addLayout(meta_row)

        scan_row = QHBoxLayout()
        scan_row.setContentsMargins(0, 0, 0, 0)
        scan_row.setSpacing(10)
        self.scan_btn = Button(
            tr("dialog.book_inspector.scan_btn"),
            ButtonVariant.HOLLOW,
            icon="search",
            tooltip=tr("dialog.book_inspector.scan_tooltip"),
            on_click=self._start_scan,
            parent=self,
        )
        scan_row.addWidget(self.scan_btn)
        self.scan_status = Label(
            "",
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
        )
        scan_row.addWidget(self.scan_status, 1)
        root.addLayout(scan_row)
        self.progress = ProgressBar(
            variant=ProgressBarVariant.THIN,
            text_visible=False,
        )
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.stats_card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(14, 10),
            spacing=8,
            radius=10,
            object_name="BookStatsCard",
            parent=self,
        )
        self.stats_grid = QGridLayout()
        self.stats_grid.setContentsMargins(0, 0, 0, 0)
        self.stats_grid.setSpacing(12)
        self.stats_card.body_layout.addLayout(self.stats_grid)
        self.stats_card.setVisible(False)
        root.addWidget(self.stats_card)

        root.addWidget(
            Label(tr("dialog.book_inspector.moves_heading"), role=TextRole.CARD_TITLE)
        )
        self.moves_container = QWidget()
        from src.gui.styles import Styles

        Styles.apply_transparent(self.moves_container)
        self.moves_layout = QVBoxLayout(self.moves_container)
        self.moves_layout.setContentsMargins(0, 0, 0, 0)
        self.moves_layout.setSpacing(4)
        root.addWidget(self.moves_container)
        root.addStretch(1)
        self._populate_moves()

    def _populate_moves(self) -> None:
        while self.moves_layout.count():
            item = self.moves_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        probe = self._service.probe(self._board)
        if not probe.entries:
            self.moves_layout.addWidget(
                Label(
                    tr("dialog.book_inspector.no_moves"),
                    role=TextRole.CAPTION,
                    tone=TextTone.MUTED,
                )
            )
            return
        for entry in probe.entries:
            row = Card(
                variant=CardVariant.GHOST,
                size=CardSize.COMPACT,
                orientation="horizontal",
                padding=(10, 6),
                spacing=8,
                radius=8,
                object_name="BookInspectorMove",
                parent=self.moves_container,
            )
            row.body_layout.addWidget(
                Label(entry.san, role=TextRole.BODY, weight=600), 0
            )
            row.body_layout.addWidget(BookWeightBar(entry.share), 0)
            detail = (
                tr(
                    "dialog.book_inspector.move_weight_learn",
                    weight=entry.weight,
                    learn=entry.learn,
                )
                if entry.learn
                else tr("dialog.book_inspector.move_weight", weight=entry.weight)
            )
            row.body_layout.addWidget(
                Label(detail, role=TextRole.MICRO, tone=TextTone.MUTED), 1
            )
            self.moves_layout.addWidget(row)

    def _start_scan(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            with chess.polyglot.open_reader(self._path) as reader:
                total = len(reader)
        except (OSError, ValueError) as exc:
            self.scan_status.setText(tr("dialog.book_inspector.cannot_scan", error=exc))
            return
        self.scan_btn.setEnabled(False)
        self.scan_status.setText(tr("dialog.book_inspector.scanning"))
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self._worker = PolyglotBookStatsWorker(self._path, self)
        self._worker.progress.connect(self._on_scan_progress)
        self._worker.finished_stats.connect(self._on_scan_finished)
        self._worker.failed.connect(self._on_scan_failed)
        self._worker.start()

    def _on_scan_progress(self, current: int, total: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(current)

    def _on_scan_finished(self, stats: BookScanStats) -> None:
        self.scan_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.scan_status.setText(
            tr("dialog.book_inspector.scanned_in", duration=f"{stats.duration:.1f}")
        )
        self._fill_stats(stats)
        self._worker = None

    def _fill_stats(self, stats: BookScanStats) -> None:
        while self.stats_grid.count():
            item = self.stats_grid.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        values = (
            (tr("dialog.book_inspector.stat.unique_positions"), f"{stats.unique_positions:,}"),
            (tr("dialog.book_inspector.stat.unique_moves"), f"{stats.unique_moves:,}"),
            (tr("dialog.book_inspector.stat.max_branching"), f"{stats.max_branching:,}"),
            (tr("dialog.book_inspector.stat.zero_weight"), f"{stats.zero_weight_entries:,}"),
            (tr("dialog.book_inspector.stat.learn_entries"), f"{stats.learn_entries:,}"),
        )
        for index, (caption, value) in enumerate(values):
            cell = QWidget()
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, 0)
            column.setSpacing(1)
            column.addWidget(Label(value, role=TextRole.BODY, weight=700))
            column.addWidget(
                Label(caption, role=TextRole.MICRO, tone=TextTone.MUTED)
            )
            self.stats_grid.addWidget(cell, index // 3, index % 3)
        self.stats_card.setVisible(True)

    def _on_scan_failed(self, message: str) -> None:
        self.scan_btn.setEnabled(True)
        self.progress.setVisible(False)
        self.scan_status.setText(tr("dialog.book_inspector.scan_failed", error=message))
        self._worker = None

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(1500)
        self._worker = None
        self._service.close()


class BookInspectorDialog(QDialog):
    """Native fallback wrapper used when no overlay host is available."""

    def __init__(
        self,
        book_name: str,
        book_path: str,
        *,
        board: chess.Board | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("dialog.book_inspector.window_title", name=book_name))
        self.resize(660, 520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(
            Label(book_name, role=TextRole.DIALOG_TITLE, weight=700)
        )
        self.panel = BookInspectorPanel(
            book_name, book_path, board=board, parent=self
        )
        layout.addWidget(self.panel, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(
            Button(tr("action.close"), ButtonVariant.HOLLOW, on_click=self.accept)
        )
        layout.addLayout(actions)

    def closeEvent(self, event) -> None:
        self.panel.shutdown()
        super().closeEvent(event)


def open_book_inspector_overlay(
    parent,
    book_name: str,
    book_path: str,
    *,
    board: chess.Board | None = None,
) -> None:
    """Open the inspector inside the current window when possible."""
    if isinstance(parent, QWidget):
        try:
            manager = OverlayManager.for_window(parent)
            card = manager.create_card(
                title=tr("dialog.book_inspector.title"),
                description=book_name,
                max_width=600,
                minimum_width=480,
                dismiss_on_escape=True,
                dismiss_on_backdrop=True,
            )
            panel = BookInspectorPanel(
                book_name, book_path, board=board, parent=card
            )
            card.set_content(panel)
            close_btn = Button(
                tr("action.close"),
                ButtonVariant.HOLLOW,
                on_click=card.reject,
                parent=card,
            )
            card.add_action(close_btn, primary=True)
            card.set_initial_focus(close_btn)
            card.add_cleanup(panel.shutdown)
            manager.open(card)
            return
        except Exception:
            logger.warning(
                "open_book_inspector_overlay failed, falling back",
                exc_info=True,
            )
    BookInspectorDialog(
        book_name, book_path, board=board, parent=parent
    ).exec()
