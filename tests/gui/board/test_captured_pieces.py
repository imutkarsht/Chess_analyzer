"""Captured-piece chip caching and rebuild rules."""

import chess

from src.gui.analysis import captured as captured_module
from src.gui.analysis.captured import CapturedPiecesWidget


def _fen_after(*uci_moves: str) -> str:
    board = chess.Board()
    for uci in uci_moves:
        board.push_uci(uci)
    return board.fen()


def test_unchanged_captures_reuse_existing_chips(qapp, monkeypatch):
    widget = CapturedPiecesWidget(side="white")
    rebuilds = []
    monkeypatch.setattr(
        captured_module, "clear_layout", lambda _layout: rebuilds.append(True)
    )

    widget.update_captured(chess.STARTING_FEN)
    rebuilds.clear()
    widget.update_captured(_fen_after("e2e4", "e7e5"))

    assert rebuilds == []
    widget.deleteLater()


def test_capture_change_rebuilds_and_theme_refresh_forces_rebuild(qapp, monkeypatch):
    widget = CapturedPiecesWidget(side="white")
    rebuilds = []
    monkeypatch.setattr(
        captured_module, "clear_layout", lambda _layout: rebuilds.append(True)
    )

    widget.update_captured(chess.STARTING_FEN)
    rebuilds.clear()
    widget.update_captured(_fen_after("e2e4", "d7d5", "e4d5"))
    assert len(rebuilds) == 1

    rebuilds.clear()
    widget.refresh_styles()
    assert len(rebuilds) == 1

    widget.update_captured(None)
    assert len(rebuilds) == 2
    widget.deleteLater()


def test_captured_pieces_render_svg_count_badges_and_player_bar(qapp):
    from src.gui.components import IconLabel

    widget = CapturedPiecesWidget(side="black")
    widget.resize(460, 48)
    widget.set_player("MagnusCarlsen", 2839)
    assert widget.player_container.isHidden() is False
    assert "MagnusCarlsen" in widget.player_label.text()

    # White missing two pawns (c2, b2) while Black lost none -> 1 grouped pawn SVG + '+2' badge
    fen = _fen_after("e2e4", "d7d5", "c2c4", "d5c4", "b2b3", "c4b3")
    widget.update_captured(fen)
    badges = widget.pieces_tray.findChildren(IconLabel)
    assert len(badges) == 1
    assert widget.pieces_tray.isHidden() is False

    # Material advantage badge (+2) sits cleanly beside the SVG tray, not nested inside it
    assert widget.advantage_badge.isHidden() is False
    assert widget.advantage_badge.text() == "+2"
    assert widget.advantage_badge.parentWidget() is widget

    # Clock + active turn state
    widget.update_clock(90)
    widget.set_active_turn(True)
    assert widget.clock_label.text() == "1:30"

    widget.set_player(None, None)
    assert widget.player_container.isHidden() is True
    widget.deleteLater()
