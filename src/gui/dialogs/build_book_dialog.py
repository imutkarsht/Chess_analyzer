# SPDX-License-Identifier: GPL-3.0-only
"""Polyglot book builder panel, overlay launcher, and dialog fallback."""

from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.backend.analysis.polyglot_build import (
    BookBuildOptions,
    BookBuildResult,
)
from src.gui.components import (
    Button,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    Label,
    NumberInput,
    OverlayManager,
    PathField,
    ProgressBar,
    ProgressBarVariant,
    Select,
    SelectSize,
    TextRole,
    TextTone,
    confirm_dialog,
)
from src.i18n import tr, trn
from src.utils.logger import logger
from src.workers.polyglot_worker import PolyglotBookBuildWorker


def _field(caption: str, control: QWidget, hint: str = "") -> QWidget:
    wrapper = QWidget()
    layout = QVBoxLayout(wrapper)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(4)
    layout.addWidget(Label(caption, role=TextRole.MICRO, tone=TextTone.MUTED))
    layout.addWidget(control)
    if hint:
        layout.addWidget(
            Label(hint, role=TextRole.MICRO, tone=TextTone.MUTED, wrap=True)
        )
    return wrapper


class BuildBookPanel(QWidget):
    """PGN → Polyglot form used inside an overlay or native dialog."""

    busy_changed = pyqtSignal(bool)
    built = pyqtSignal(object)
    cancelled = pyqtSignal()
    add_requested = pyqtSignal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._worker: PolyglotBookBuildWorker | None = None
        self._last_result: BookBuildResult | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(14)

        source_card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(14, 12),
            spacing=10,
            radius=10,
            object_name="BuildBookSource",
            parent=self,
        )
        source_card.body_layout.addWidget(
            Label(tr("dialog.build_book.source_title"), role=TextRole.CARD_TITLE)
        )
        self.pgn_field = PathField(
            tr("dialog.build_book.pgn_placeholder"),
            browse_callback=self._browse_pgn,
            parent=self,
        )
        source_card.body_layout.addWidget(
            _field(tr("dialog.build_book.pgn_label"), self.pgn_field)
        )
        self.output_field = PathField(
            tr("dialog.build_book.output_placeholder"),
            browse_callback=self._browse_output,
            parent=self,
        )
        source_card.body_layout.addWidget(
            _field(
                tr("dialog.build_book.output_label"),
                self.output_field,
                tr("dialog.build_book.output_hint"),
            )
        )
        root.addWidget(source_card)

        rules_card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(14, 12),
            spacing=10,
            radius=10,
            object_name="BuildBookRules",
            parent=self,
        )
        rules_card.body_layout.addWidget(
            Label(tr("dialog.build_book.rules_title"), role=TextRole.CARD_TITLE)
        )
        rules = QGridLayout()
        rules.setContentsMargins(0, 0, 0, 0)
        rules.setHorizontalSpacing(12)
        rules.setVerticalSpacing(10)
        rules.setColumnStretch(0, 1)
        rules.setColumnStretch(1, 1)
        self.side_select = Select(
            [
                (tr("dialog.build_book.side.both"), "both"),
                (tr("dialog.build_book.side.white"), "white"),
                (tr("dialog.build_book.side.black"), "black"),
            ],
            value="both",
            size=SelectSize.SM,
            parent=self,
        )
        self.max_ply = NumberInput(
            4, 200, 2, tr("dialog.build_book.unit.plies"), width=130, parent=self
        )
        self.max_ply.setValue(40)
        self.min_games = NumberInput(
            1, 100000, 1, tr("dialog.build_book.unit.games"), width=130, parent=self
        )
        self.min_games.setValue(1)
        self.weight_select = Select(
            [
                (tr("dialog.build_book.weight.frequency"), "frequency"),
                (tr("dialog.build_book.weight.score"), "score"),
            ],
            value="frequency",
            size=SelectSize.SM,
            parent=self,
        )
        rules.addWidget(_field(tr("dialog.build_book.moves_label"), self.side_select), 0, 0)
        rules.addWidget(
            _field(
                tr("dialog.build_book.max_depth_label"),
                self.max_ply,
                tr("dialog.build_book.max_depth_hint"),
            ),
            0,
            1,
        )
        rules.addWidget(
            _field(
                tr("dialog.build_book.min_games_label"),
                self.min_games,
                tr("dialog.build_book.min_games_hint"),
            ),
            1,
            0,
        )
        rules.addWidget(
            _field(
                tr("dialog.build_book.weighting_label"),
                self.weight_select,
                tr("dialog.build_book.weighting_hint"),
            ),
            1,
            1,
        )
        rules_card.body_layout.addLayout(rules)
        root.addWidget(rules_card)

        self.progress = ProgressBar(
            variant=ProgressBarVariant.THIN, text_visible=False
        )
        self.progress.setVisible(False)
        root.addWidget(self.progress)
        self.status = Label("", role=TextRole.MICRO, tone=TextTone.MUTED)
        root.addWidget(self.status)

        self.success_card = Card(
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(14, 12),
            spacing=8,
            radius=10,
            object_name="BuildBookSuccess",
            parent=self,
        )
        self.success_label = Label(
            "",
            role=TextRole.BODY,
            weight=600,
            wrap=True,
        )
        self.success_card.body_layout.addWidget(self.success_label)
        self.add_btn = Button(
            tr("dialog.build_book.add_library_btn"),
            ButtonVariant.PRIMARY,
            icon="plus",
            on_click=self._emit_add,
            parent=self,
        )
        self.success_card.body_layout.addWidget(self.add_btn)
        self.success_card.setVisible(False)
        root.addWidget(self.success_card)
        root.addStretch(1)

    def _browse_pgn(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            tr("dialog.build_book.select_pgn_title"),
            "",
            tr("dialog.build_book.select_pgn_filter"),
        )
        if path:
            self.pgn_field.line_edit.setText(path)

    def _browse_output(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self,
            tr("dialog.build_book.save_title"),
            "",
            tr("dialog.build_book.save_filter"),
        )
        if path:
            if not path.lower().endswith(".bin"):
                path += ".bin"
            self.output_field.line_edit.setText(path)

    def is_building(self) -> bool:
        return self._worker is not None and self._worker.isRunning()

    def cancel_build(self) -> None:
        if not self.is_building():
            return
        self.status.setText(tr("dialog.build_book.cancelling"))
        self._worker.cancel()

    def start_build(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        source = self.pgn_field.line_edit.text().strip()
        output = self.output_field.line_edit.text().strip()
        if not source or not Path(source).is_file():
            self.status.setText(tr("dialog.build_book.error.missing_pgn"))
            return
        if not output:
            self.status.setText(tr("dialog.build_book.error.missing_output"))
            return
        if not output.lower().endswith(".bin"):
            output += ".bin"
            self.output_field.line_edit.setText(output)
        if Path(output).exists() and not confirm_dialog(
            self,
            tr("dialog.build_book.overwrite_title"),
            tr("dialog.build_book.overwrite_body", path=output),
            confirm_label=tr("dialog.build_book.overwrite_confirm"),
        ):
            return
        options = BookBuildOptions(
            side=self.side_select.current_value(),
            max_ply=self.max_ply.value(),
            min_games=self.min_games.value(),
            weight_mode=self.weight_select.current_value(),
        )
        self.success_card.setVisible(False)
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setVisible(True)
        self.status.setText(tr("dialog.build_book.building"))
        self.busy_changed.emit(True)
        self._worker = PolyglotBookBuildWorker(source, output, options, self)
        self._worker.progress.connect(self._on_progress)
        self._worker.finished_build.connect(self._on_finished)
        self._worker.failed.connect(self._on_failed)
        self._worker.cancelled.connect(self._on_cancelled)
        self._worker.start()

    def _on_progress(self, current: int, total: int, games: int) -> None:
        self.progress.setRange(0, max(1, total))
        self.progress.setValue(current)
        self.status.setText(
            trn("dialog.build_book.progress", games, count=f"{games:,}")
        )

    def _on_finished(self, result: BookBuildResult) -> None:
        self._last_result = result
        self.busy_changed.emit(False)
        self.progress.setVisible(False)
        self.status.setText(
            tr(
                "dialog.build_book.built_status",
                records=f"{result.records:,}",
                games=f"{result.games:,}",
            )
        )
        self.success_label.setText(
            tr("dialog.build_book.ready", name=Path(result.output_path).name)
        )
        self.success_card.setVisible(True)
        self.built.emit(result)
        self._worker = None

    def _on_failed(self, message: str) -> None:
        self.busy_changed.emit(False)
        self.progress.setVisible(False)
        self.status.setText(tr("dialog.build_book.failed", error=message))
        self._worker = None

    def _on_cancelled(self) -> None:
        self.busy_changed.emit(False)
        self.progress.setVisible(False)
        self.status.setText(tr("dialog.build_book.cancelled"))
        self._worker = None
        self.cancelled.emit()

    def _emit_add(self) -> None:
        if self._last_result is not None:
            self.add_requested.emit(self._last_result.output_path)

    def shutdown(self) -> None:
        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(1500)
        self._worker = None


class BuildBookDialog(QDialog):
    """Native fallback wrapper used when no overlay host is available."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("dialog.build_book.title"))
        self.resize(700, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        layout.addWidget(
            Label(tr("dialog.build_book.title"), role=TextRole.DIALOG_TITLE, weight=700)
        )
        self.panel = BuildBookPanel(self)
        self.panel.busy_changed.connect(self._set_busy)
        layout.addWidget(self.panel, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        self.close_btn = Button(
            tr("action.close"), ButtonVariant.HOLLOW, on_click=self._on_close
        )
        actions.addWidget(self.close_btn)
        self.build_btn = Button(
            tr("dialog.build_book.build_btn"),
            ButtonVariant.PRIMARY,
            icon="file-import",
            on_click=self.panel.start_build,
        )
        actions.addWidget(self.build_btn)
        layout.addLayout(actions)

    def _set_busy(self, busy: bool) -> None:
        self.build_btn.setEnabled(not busy)
        self.close_btn.setText(
            tr("dialog.build_book.cancel_build_btn") if busy else tr("action.close")
        )

    def _on_close(self) -> None:
        if self.panel.is_building():
            self.panel.cancel_build()
            return
        self.accept()

    def closeEvent(self, event) -> None:
        if self.panel.is_building():
            self.panel.cancel_build()
            event.ignore()
            return
        self.panel.shutdown()
        super().closeEvent(event)


def open_build_book_overlay(parent, *, on_add=None) -> None:
    """Open the builder inside the current window when possible."""
    if isinstance(parent, QWidget):
        try:
            manager = OverlayManager.for_window(parent)
            card = manager.create_card(
                title=tr("dialog.build_book.overlay_title"),
                description=tr("dialog.build_book.overlay_description"),
                max_width=700,
                minimum_width=520,
                dismiss_on_escape=True,
                dismiss_on_backdrop=True,
            )
            panel = BuildBookPanel(card)
            card.set_content(panel)

            def on_cancel() -> None:
                if panel.is_building():
                    panel.cancel_build()
                else:
                    card.reject()

            cancel_btn = Button(
                tr("action.cancel"),
                ButtonVariant.HOLLOW,
                on_click=on_cancel,
                parent=card,
            )
            card.add_action(cancel_btn)
            build_btn = Button(
                tr("dialog.build_book.build_btn"),
                ButtonVariant.PRIMARY,
                icon="file-import",
                on_click=panel.start_build,
                parent=card,
            )
            card.add_action(build_btn, primary=True)
            card.set_initial_focus(build_btn)

            def set_busy(busy: bool) -> None:
                build_btn.setEnabled(not busy)
                cancel_btn.setText(
                    tr("dialog.build_book.cancel_build_btn")
                    if busy
                    else tr("action.cancel")
                )
                card.dismiss_on_escape = not busy
                card.dismiss_on_backdrop = not busy
                card.close_button.setVisible(not busy)

            def add_to_library(path: str) -> None:
                if on_add is not None:
                    on_add(path)
                card.accept()

            panel.busy_changed.connect(set_busy)
            panel.add_requested.connect(add_to_library)
            if on_add is None:
                panel.add_btn.setVisible(False)
            card.add_cleanup(panel.shutdown)
            manager.open(card)
            return
        except Exception:
            logger.warning(
                "open_build_book_overlay failed, falling back",
                exc_info=True,
            )
    dialog = BuildBookDialog(parent)
    if on_add is not None:
        def add_and_close(path: str) -> None:
            on_add(path)
            dialog.accept()

        dialog.panel.add_requested.connect(add_and_close)
    else:
        dialog.panel.add_btn.setVisible(False)
    try:
        dialog.exec()
    finally:
        dialog.deleteLater()
