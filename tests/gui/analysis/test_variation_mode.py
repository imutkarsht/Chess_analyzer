"""Variation mode: persistent branches and auto-played engine lines."""

import chess
from PyQt6.QtCore import QObject, pyqtSignal

from src.backend.analysis.engine_line import EngineLine
from src.gui.analysis.variation import VariationGraph, VariationMode
from src.gui.board import Board

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
AFTER_D4 = "rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1"


class _StubMoveList(QObject):
    lines_updated = pyqtSignal(list, str)

    def __init__(self):
        super().__init__()
        self.requests = []

    def begin_variation(self, fen, is_white):
        self.requests.append((fen, is_white))
        self.lines_updated.emit([], fen)

    def end_variation(self):
        self.requests.append((None, None))


def _mode():
    board = Board()
    panel = _StubMoveList()
    graph = VariationGraph()
    return VariationMode(board, panel, graph), board, panel, graph


def test_variation_scroll_viewport_uses_theme_template(qapp):
    """The scroll viewport must not keep the previous theme's background."""
    from pathlib import Path

    graph = VariationGraph()

    assert graph.scroll.objectName() == "VariationScroll"
    assert graph.scroll.viewport().objectName() == "VariationViewport"

    template = (
        Path(__file__).resolve().parents[3]
        / "src"
        / "gui"
        / "theme"
        / "theme_template.qss"
    ).read_text(encoding="utf-8")
    assert "QScrollArea#VariationScroll" in template
    assert "QWidget#VariationViewport" in template


def test_entry_autoplays_and_engine_updates_ghost_and_cache(qapp):
    mode, board, panel, graph = _mode()

    assert mode.enter(chess.STARTING_FEN, "e2e4", return_index=4) is True

    assert board.dimmed is True
    assert board.board.fen() == AFTER_E4
    assert graph.isHidden() is False
    assert len(mode.tree.branches) == 1
    assert mode.tree.branches[0].name == "e4"
    assert mode.sans == ["e4"]
    assert panel.requests[-1][0] == AFTER_E4

    # Scores are White-perspective already, so the +30cp stays +30.
    panel.lines_updated.emit(
        [EngineLine(rank=1, depth=12, cp=30, pv_uci=("e7e5",), pv_san="1... e5")],
        AFTER_E4,
    )
    assert mode._best_uci == "e7e5"
    assert mode.tree.active_node.eval_cp == 30
    assert graph._ghost_san == "e5"

    # Rewind and play a different first move: the old branch survives.
    mode.undo()
    mode.play_uci("d2d4")
    assert board.board.fen() == AFTER_D4
    assert [branch.name for branch in mode.tree.branches] == ["e4", "d4"]

    # Clicking the first branch chip checks out its tip.
    graph.branch_clicked.emit(mode.tree.branches[0].branch_id)
    assert board.board.fen() == AFTER_E4


def test_exit_keeps_the_tree_and_reentry_restores_it(qapp):
    mode, board, panel, graph = _mode()
    restored = []
    mode.exited.connect(restored.append)

    mode.enter(chess.STARTING_FEN, "e2e4", return_index=7)
    mode.undo()
    mode.play_uci("d2d4")
    tree = mode.tree

    mode.exit()

    assert restored == [7]
    assert mode.is_active is False
    assert graph.isHidden() is True
    assert board.interactive is False
    assert panel.requests[-1] == (None, None)

    assert mode.open_tree(chess.STARTING_FEN, return_index=3) is True
    assert mode.tree is tree
    assert len(mode.tree.branches) == 2
    assert board.board.fen() == AFTER_D4  # resumes at the last active node


def test_variation_ignores_duplicate_move_made_for_active_node():
    mode, board, _panel, _graph = _mode()
    mode.enter(chess.STARTING_FEN, "e2e4", return_index=0)
    assert mode.tree is not None
    branch_count_before = mode.tree.branch_count()

    # MainWindow._on_board_move_made may enter variation before VariationMode's
    # own move_made slot fires in the same emission; duplicate FEN must no-op.
    mode._on_move_made(board.board.fen())
    assert mode.tree.branch_count() == branch_count_before
    assert len(mode.sans) == 1


def test_board_interactive_overlays_preserve_game_move_badge(qapp):
    from types import SimpleNamespace

    from src.gui.board import Board, BoardConfig

    board = Board(BoardConfig(classification_overlay="game_move"))
    game = SimpleNamespace(
        metadata=SimpleNamespace(chess960=False),
        moves=[
            SimpleNamespace(
                uci="e2e4",
                fen_before=chess.STARTING_FEN,
                classification="Best",
                eval_after_cp=20.0,
                eval_after_mate=None,
            )
        ],
    )
    board.load_game(game)
    board.set_position(0)
    board.set_interactive(True)
    # Selecting a square draws legal dots without removing the game move badge.
    board.legal_destinations = [chess.D5, chess.E5]
    board.draw_interactive_overlays()
    assert board.overlay_layout.count() >= 2

    # Once dimmed in variation mode, main-game classification badge stays hidden.
    board.set_dimmed(True)
    board.legal_destinations = []
    board.draw_interactive_overlays()
    assert board.overlay_layout.count() == 0
    board.deleteLater()


def test_analysis_board_move_routing_advances_or_forks_variation(qapp):
    from types import SimpleNamespace

    from src.gui.main_window.window import MainWindow

    calls = []

    def _enter_var(fen, uci):
        host.variation.is_active = True
        calls.append(("variation", fen, uci))

    host = SimpleNamespace(
        variation=SimpleNamespace(is_active=False),
        current_game=SimpleNamespace(moves=[SimpleNamespace(uci="e2e4"), SimpleNamespace(uci="e7e5")]),
        analysis_controller=SimpleNamespace(_full_analysis_running=False),
        board_widget=SimpleNamespace(board=chess.Board(), current_move_index=-1),
        on_move_selected=lambda idx, silent=False: calls.append(("select", idx, silent)),
        _on_variation_requested=_enter_var,
        _set_status=lambda msg, kind="info": calls.append(("status", msg, kind)),
    )

    # 1. Playing the next main-line move (e2e4) advances sequence without forking.
    host.board_widget.board.push_uci("e2e4")
    MainWindow._on_board_move_made(host, host.board_widget.board.fen())
    assert calls[-1] == ("select", 0, True)

    # 2. Playing a different legal move (d2d4 instead of e7e5 after 1. e4) enters variations.
    host.board_widget.board = chess.Board()
    host.board_widget.board.push_uci("e2e4")
    pre_fen = host.board_widget.board.fen()
    host.board_widget.board.push_uci("c7c5")
    host.board_widget.current_move_index = 0
    MainWindow._on_board_move_made(host, host.board_widget.board.fen())
    assert calls[-1] == ("variation", pre_fen, "c7c5")

    # 3. Full analysis running rejects the move cleanly and restores position.
    host.analysis_controller._full_analysis_running = True
    host.variation.is_active = False
    MainWindow._on_board_move_made(host, host.board_widget.board.fen())
    assert calls[-2][0] == "status"
    assert calls[-1] == ("select", 0, True)
