# SPDX-License-Identifier: GPL-3.0-only
"""Opening-book library settings and inspector tests."""

from __future__ import annotations

import chess

from src.backend.analysis.polyglot_library import make_book_descriptor
from src.gui.dialogs.book_inspector_dialog import BookInspectorDialog
from src.gui.views.settings.book_settings import BookSettings
from tests.support.fakes import make_config
from tests.support.polyglot_books import write_book_from_positions


def _book(path, *, e4=60, d4=40):
    board = chess.Board()
    return write_book_from_positions(
        path,
        [
            (board, chess.Move.from_uci("e2e4"), e4),
            (board, chess.Move.from_uci("d2d4"), d4),
        ],
    )


def _config(paths: list):
    books = []
    for index, path in enumerate(paths):
        descriptor = make_book_descriptor(f"Book {index + 1}", str(path))
        books.append(
            {
                "id": descriptor.id,
                "name": descriptor.name,
                "path": descriptor.path,
                "enabled": True,
            }
        )
    return make_config(
        polyglot_books=books,
        polyglot_lookup_mode="first",
        polyglot_active_book=books[0]["id"] if books else "",
    )


def test_library_lists_books_and_active_selection(qapp, tmp_path):
    config = _config([_book(tmp_path / "a.bin")])
    widget = BookSettings(config)

    assert len(widget._cards) == 1
    assert widget.empty_label.isHidden()
    assert not widget.lookup_label.isHidden()
    assert not widget.lookup_control.isHidden()
    assert not widget.active_label.isHidden()
    assert not widget.active_select.isHidden()
    assert widget.active_select.count() == 2
    assert widget.lookup_control.value() == "first"
    widget.deleteLater()


def test_empty_library_hides_lookup_and_active_controls(qapp):
    widget = BookSettings(_config([]))

    assert not widget.empty_label.isHidden()
    assert widget.lookup_label.isHidden()
    assert widget.lookup_control.isHidden()
    assert widget.active_label.isHidden()
    assert widget.active_select.isHidden()
    widget.deleteLater()


def test_toggle_and_reorder_update_config(qapp, tmp_path):
    config = _config(
        [
            _book(tmp_path / "a.bin"),
            _book(tmp_path / "b.bin", e4=40, d4=60),
        ]
    )
    widget = BookSettings(config)
    first_id = config.polyglot_books[0]["id"]

    widget._cards[0].enabled_checkbox.setChecked(False)
    assert config.polyglot_books[0]["enabled"] is False

    widget = BookSettings(config)
    widget._cards[0].down_btn.click()
    assert config.polyglot_books[0]["id"] != first_id
    widget.deleteLater()


def test_inspector_shows_root_moves(qapp, tmp_path):
    path = _book(tmp_path / "a.bin")
    dialog = BookInspectorDialog("Book A", str(path))

    assert dialog.panel.moves_layout.count() == 2
    assert str(path) in dialog.panel.path_label.text()
    dialog.close()
    dialog.deleteLater()
