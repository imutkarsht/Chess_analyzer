"""Lifecycle contract for the MainWindow analysis controller."""

from __future__ import annotations

from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QWidget

from src.gui.app.analysis_controller import AnalysisController


class _StubWorker(QObject):
    progress = pyqtSignal(int, int)
    move_analyzed = pyqtSignal(int, dict)
    finished = pyqtSignal(object)
    cancelled = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self) -> None:
        super().__init__()
        self.stopped = False
        self._running = True

    def isRunning(self) -> bool:
        return self._running

    def stop(self) -> None:
        self.stopped = True
        self._running = False

    def wait(self, *_args) -> None:
        pass


def test_controller_attaches_to_the_window_and_shutdown_releases_state(qapp):
    host = QWidget()
    controller = AnalysisController()
    worker = _StubWorker()
    timer = QTimer()

    controller.attach(host)
    controller.worker = worker
    controller._analysis_ui_timer = timer

    controller.shutdown()

    assert controller.parent() is host
    assert worker.stopped is True
    assert controller.worker is None
    assert controller._analysis_ui_timer is None

    host.deleteLater()


def test_restore_analysis_view_updates_matching_move_list_in_place(qapp, mocker):
    from types import SimpleNamespace

    import chess

    from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis
    from src.gui.analysis.moves.panel import MoveListPanel

    mocker.patch("src.gui.analysis.moves.panel.LiveEngineSession")
    panel = MoveListPanel()
    moves = [
        MoveAnalysis(1, 1, "e4", "e2e4", chess.STARTING_FEN),
        MoveAnalysis(
            1,
            2,
            "e5",
            "e7e5",
            "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1",
        ),
    ]
    game = GameAnalysis("gid-1", GameMetadata(white="W", black="B"), moves, "pgn")
    panel.set_game(game)
    cell_before = panel._move_widgets[0]

    game.moves[0].classification = "Best"
    graph_widget = SimpleNamespace(update_progress=mocker.Mock())
    host = QWidget()
    host.current_game = game
    host.move_list_panel = panel
    host.board_widget = SimpleNamespace(current_move_index=0)
    host.analysis_panel = SimpleNamespace(
        set_game=mocker.Mock(), graph_widget=graph_widget
    )
    host.on_move_selected = mocker.Mock()
    controller = AnalysisController()
    controller.attach(host)

    controller.on_move_analyzed(1, {"classification": "Good", "eval_after_cp": 25})
    controller._prepare_analysis_end(game)
    graph_widget.update_progress.assert_not_called()

    controller._restore_analysis_view(game, 0)

    assert panel._move_widgets[0] is cell_before
    assert panel.move_list.entries[0].classification == "Best"
    host.analysis_panel.set_game.assert_called_once_with(game)
    host.on_move_selected.assert_called_once_with(0, silent=True, manual=False)

    # Mismatched game falls back to full set_game rebuild.
    other = GameAnalysis(
        "gid-2",
        GameMetadata(white="W", black="B"),
        [MoveAnalysis(1, 1, "d4", "d2d4", chess.STARTING_FEN)],
        "pgn2",
    )
    controller._restore_analysis_view(other, 0)
    assert panel.current_game is other
    assert panel._move_widgets[0] is not cell_before
    host.deleteLater()
