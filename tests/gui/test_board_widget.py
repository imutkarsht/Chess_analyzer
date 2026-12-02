"""Eval-bar rendering and analysis-position replay for the board."""

import chess

from src.backend.storage.models import GameAnalysis, GameMetadata, MoveAnalysis
from src.gui.board import Board, EvalBarWidget


def test_eval_label_is_drawn_when_white_wins(qapp):
    """The label must stay inside the bar on the white (winning) side."""
    bar = EvalBarWidget()
    bar.resize(24, 200)
    bar.set_eval(0, 3)  # mate snaps the bar to a full white fill

    image = bar.grab().toImage()
    bottom = int(image.height() * 0.9)
    dark_pixels = sum(
        1
        for x in range(image.width())
        for y in range(bottom, image.height())
        if image.pixelColor(x, y).lightness() < 128
    )
    assert dark_pixels > 0


def test_eval_bar_animates_to_its_target(qapp, qtbot, monkeypatch):
    from src.gui.theme import Motion

    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    bar = EvalBarWidget()
    bar.resize(24, 200)
    qtbot.addWidget(bar)
    bar.show()

    bar.set_eval(200, None)

    qtbot.waitUntil(lambda: bar.cp == 200.0, timeout=500)


def test_position_change_crossfades_the_board(qapp, qtbot, monkeypatch):
    from src.gui.theme import Motion

    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    board = Board()
    qtbot.addWidget(board)
    board.resize(420, 420)
    board.show()

    board.set_position(-1)

    assert board._board_transition_overlay is not None
    qtbot.waitUntil(
        lambda: board._board_transition_overlay is None,
        timeout=500,
    )


def test_move_slides_the_piece_to_its_destination(qapp, qtbot, monkeypatch):
    from src.gui.theme import Motion

    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    move = MoveAnalysis(1, 1, "e4", "e2e4", chess.STARTING_FEN)
    game = GameAnalysis("id", GameMetadata(), [move], "pgn")
    board = Board()
    qtbot.addWidget(board)
    board.resize(420, 420)
    board.show()
    board.load_game(game)

    board.set_position(0)

    assert board._piece_transition_labels
    assert board._piece_transition_masks
    qtbot.waitUntil(
        lambda: not board._piece_transition_labels,
        timeout=500,
    )
    assert board.board.piece_at(chess.E4) is not None


def test_analysis_position_renders_arrow_and_keeps_game_replay(qapp):
    """Variation rendering must not destroy the moves exit needs to restore."""
    move = MoveAnalysis(1, 1, "e4", "e2e4", chess.STARTING_FEN)
    game = GameAnalysis("id", GameMetadata(), [move], "pgn")
    widget = Board()
    widget.resize(390, 390)
    widget.show()
    widget.load_game(game)
    qapp.processEvents()

    widget.load_analysis_position(chess.STARTING_FEN)
    widget.set_best_move("e2e4")
    widget.set_dimmed(True)
    widget.repaint()

    assert widget.interactive is True
    assert widget.game_moves == game.moves
    annotated_img = widget.svg_widget.grab().toImage()

    widget.board.push_uci("e2e4")
    assert widget.undo_move() is True
    assert widget.board.fen() == chess.STARTING_FEN

    # Back to playback: the game position is restored, analysis chrome is gone.
    widget.set_best_move(None)
    widget.set_dimmed(False)
    widget.set_position(0)
    widget.repaint()
    assert widget.board.peek().uci() == "e2e4"
    assert widget.svg_widget.grab().toImage() != annotated_img


def test_board_reuses_background_pixmap_across_moves(qapp):
    """Move stepping must reuse the cached background pixmap across positions."""
    m1 = MoveAnalysis(1, 1, "e4", "e2e4", chess.STARTING_FEN)
    fen2 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    m2 = MoveAnalysis(1, 2, "e5", "e7e5", fen2)
    game = GameAnalysis("id", GameMetadata(), [m1, m2], "pgn")

    board = Board()
    board.resize(390, 390)
    board.show()
    board.load_game(game)
    board.repaint()
    qapp.processEvents()

    bg_before = board.svg_widget._bg_pixmap
    assert not bg_before.isNull()

    board.set_position(0)
    board.repaint()
    board.set_position(1)
    board.repaint()

    assert board.svg_widget._bg_pixmap is bg_before
    assert not board.svg_widget.grab().toImage().isNull()
