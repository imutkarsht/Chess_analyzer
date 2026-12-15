"""
PGN File panel for the Load Game dialog.
"""
from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QHBoxLayout, QVBoxLayout, QWidget

from src.backend.storage.game_history import GameHistoryManager
from src.backend.storage.pgn_parser import PGNIndex
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Label,
    TextRole,
    TextTone,
    ToastManager,
)
from src.gui.dialogs.load_game.drop_zone import DropZone
from src.gui.import_workspace import GameBatch
from src.gui.utils.worker_registry import register_worker, remove_worker
from src.i18n import tr
from src.workers.imports import PgnIndexWorker


class PgnFilePanel(QWidget):
    """Source page for local PGN files; indexing runs off the UI thread."""

    batch_ready = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._index: PGNIndex | None = None
        self._worker: PgnIndexWorker | None = None
        self._source_label = ""
        self._setup_ui()

    def _setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        self._drop_zone = DropZone()
        self._drop_zone.setToolTip(tr("dialog.load_game.drop_tooltip"))
        self._drop_zone.setMinimumHeight(190)
        self._drop_zone.setMaximumHeight(240)
        self._drop_zone.file_dropped.connect(self._load_file)
        self._drop_zone.clicked.connect(self._browse)
        root.addWidget(self._drop_zone)

        self._browse_btn = Button(
            tr("dialog.load_game.browse_files_btn"),
            ButtonVariant.HOLLOW,
            ButtonSize.MD,
            icon="folder-open",
            tooltip=tr("dialog.load_game.browse_files_tooltip"),
            on_click=self._browse,
        )
        self._browse_btn.setMaximumWidth(180)
        browse_row = QHBoxLayout()
        browse_row.setContentsMargins(0, 0, 0, 0)
        browse_row.addStretch(1)
        browse_row.addWidget(self._browse_btn)
        browse_row.addStretch(1)
        root.addLayout(browse_row)

        self._loading_row = QWidget()
        loading_layout = QHBoxLayout(self._loading_row)
        loading_layout.setContentsMargins(0, 0, 0, 0)
        self._loading_label = Label(
            tr("dialog.load_game.reading_pgn"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        self._cancel_btn = Button(
            tr("action.cancel"),
            ButtonVariant.GHOST,
            ButtonSize.SM,
            tooltip=tr("dialog.load_game.cancel_pgn_file_tooltip"),
            on_click=self._cancel_index,
        )
        loading_layout.addWidget(self._loading_label)
        loading_layout.addStretch(1)
        loading_layout.addWidget(self._cancel_btn)
        self._loading_row.setVisible(False)
        root.addWidget(self._loading_row)
        root.addStretch(1)

    # ── File loading ────────────────────────────────────────────────────────
    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dialog.load_game.open_pgn_title"),
            "",
            tr("dialog.load_game.open_pgn_filter"),
        )
        if path:
            self._load_file(path)

    def _load_file(self, path: str):
        self._cancel_index()
        self._source_label = tr("dialog.load_game.source_pgn_file", name=Path(path).name)
        self._show_loading()

        worker = PgnIndexWorker(path=path)
        self._worker = worker
        worker.completed.connect(
            lambda result, w=worker: self._on_indexed(result, w)
        )
        worker.failed.connect(
            lambda message, w=worker: self._on_failed(message, w)
        )
        worker.cancelled.connect(lambda w=worker: self._on_cancelled(w))
        worker.finished.connect(lambda w=worker: remove_worker(w))
        register_worker(worker)
        worker.start()

    def _finish_worker(self, worker: PgnIndexWorker) -> None:
        if worker is self._worker:
            self._worker = None

    def _on_indexed(self, index: PGNIndex, worker: PgnIndexWorker) -> None:
        if worker is not self._worker:
            return
        self._finish_worker(worker)

        if not index.games:
            ToastManager.warning(self, tr("dialog.load_game.no_games_in_file"))
            self._show_idle()
            return

        self._index = index
        batch = GameBatch.from_pgn_index(
            index,
            GameHistoryManager().get_game_identity_keys(),
            self._source_label,
        )
        self._show_idle()
        self.batch_ready.emit(batch)

    def _on_failed(self, message: str, worker: PgnIndexWorker) -> None:
        if worker is not self._worker:
            return
        self._finish_worker(worker)
        self._show_idle()
        ToastManager.error(self, message)

    def _on_cancelled(self, worker: PgnIndexWorker) -> None:
        if worker is not self._worker:
            return
        self._finish_worker(worker)
        self._show_idle()

    def _cancel_index(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None

    def _show_loading(self) -> None:
        self._drop_zone.setVisible(False)
        self._browse_btn.setVisible(False)
        self._loading_row.setVisible(True)

    def _show_idle(self) -> None:
        self._loading_row.setVisible(False)
        self._drop_zone.setVisible(True)
        self._browse_btn.setVisible(True)
        self._drop_zone._set_idle()

    def _clear(self):
        self._cancel_index()
        self._index = None
        self._show_idle()

    def reset(self):
        """Called when the user switches away from this source tab."""
        self._clear()

    def shutdown(self) -> None:
        """Cancel work when the dialog is closing."""
        self._cancel_index()
        self._index = None
