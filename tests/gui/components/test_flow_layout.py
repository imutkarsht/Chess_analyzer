# SPDX-License-Identifier: GPL-3.0-only
"""Shared FlowLayout: wrapping button rows and shrinkable inline labels."""

from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QSizePolicy, QVBoxLayout, QWidget

from src.gui.components import (
    Button,
    ButtonVariant,
    FlowLayout,
    Label,
    TextRole,
    TextTone,
)


def _flow_host(*, alignment=Qt.AlignmentFlag.AlignLeft):
    host = QWidget()
    policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    policy.setHeightForWidth(True)
    host.setSizePolicy(policy)
    layout = FlowLayout(
        host,
        horizontal_spacing=10,
        vertical_spacing=8,
        alignment=alignment,
    )
    return host, layout


def _window_with(host: QWidget) -> QWidget:
    window = QWidget()
    root = QVBoxLayout(window)
    root.addWidget(host)
    root.addStretch(1)
    return window


def test_flow_layout_wraps_buttons_instead_of_clipping(qtbot, qapp):
    host, flow = _flow_host(alignment=Qt.AlignmentFlag.AlignHCenter)
    load_btn = Button(
        "Charger une partie", ButtonVariant.PRIMARY, icon="fa5s.folder-open"
    )
    paste_btn = Button("Coller le PGN", ButtonVariant.FILLED, icon="fa5s.paste")
    flow.addWidget(load_btn)
    flow.addWidget(paste_btn)
    window = _window_with(host)
    qtbot.addWidget(window)

    window.resize(700, 200)
    window.show()
    qapp.processEvents()
    assert load_btn.geometry().top() == paste_btn.geometry().top()
    assert paste_btn.geometry().right() < host.width()

    window.resize(230, 200)
    qapp.processEvents()
    assert paste_btn.geometry().top() > load_btn.geometry().top()
    for button in (load_btn, paste_btn):
        assert button.geometry().right() < host.width()
        assert button.width() >= button.minimumWidth()
        assert button.geometry().bottom() < host.height()


def test_flow_layout_wraps_long_labels_within_the_row(qtbot, qapp):
    host, flow = _flow_host(alignment=Qt.AlignmentFlag.AlignHCenter)
    label = Label(
        "Déposez un .pgn n'importe où dans la fenêtre pour l'analyser",
        role=TextRole.CAPTION,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    flow.addWidget(label)
    window = _window_with(host)
    qtbot.addWidget(window)

    window.resize(700, 200)
    window.show()
    qapp.processEvents()
    wide_width = label.width()

    window.resize(200, 200)
    qapp.processEvents()
    assert label.width() <= host.width()
    assert label.width() < wide_width
    assert label.height() >= label.heightForWidth(label.width())
    assert label.geometry().bottom() < host.height()
