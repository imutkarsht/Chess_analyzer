# SPDX-License-Identifier: GPL-3.0-only
"""Central Card, CardGroup, and CardList component tests."""

import pytest
from PyQt6.QtCore import QEvent, QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import (
    QColor,
    QContextMenuEvent,
    QDragEnterEvent,
    QDragLeaveEvent,
    QDragMoveEvent,
    QDropEvent,
    QEnterEvent,
    QMouseEvent,
)

from src.gui.components import (
    Button,
    Card,
    CardGroup,
    CardList,
    CardSelectionIndicator,
    CardSize,
    CardVariant,
    Checkbox,
    Label,
)
from src.gui.components.display.card import CARD_DRAG_MIME
from src.gui.styles import Styles
from src.gui.theme import Motion, ThemeManager


def _make_card(qtbot, **kwargs) -> Card:
    card = Card(**kwargs)
    qtbot.addWidget(card)
    return card


def _click_widget(qtbot, widget, pos: QPoint | None = None) -> None:
    target_pos = pos or widget.rect().center()
    qtbot.mouseClick(widget, Qt.MouseButton.LeftButton, pos=target_pos)


@pytest.mark.parametrize(
    "variant",
    list(CardVariant),
)
def test_card_variants_initialize_and_paint(qtbot, variant: CardVariant) -> None:
    card = _make_card(qtbot, variant=variant, title="Variant", subtitle="Sub")
    card.resize(260, 120)
    card.show()

    assert card.variant == variant
    assert card.property("card") == "true"
    assert card.property("cardVariant") == variant.value
    card.repaint()


@pytest.mark.parametrize(
    ("size", "expected_min_pad"),
    [
        (CardSize.COMPACT, 8),
        (CardSize.SM, 12),
        (CardSize.MD, 16),
        (CardSize.LG, 20),
    ],
)
def test_card_size_presets_and_runtime_override(qtbot, size: CardSize, expected_min_pad: int) -> None:
    card = _make_card(qtbot, size=size)
    margins = card._root_layout.contentsMargins()  # noqa: SLF001 - verify resolved spacing token
    assert card.size_preset == size
    assert margins.top() == expected_min_pad

    card.set_size(CardSize.LG)
    assert card.size_preset == CardSize.LG
    assert card.property("cardSize") == "lg"


def test_card_dimension_and_spacing_overrides(qtbot) -> None:
    card = _make_card(
        qtbot,
        width=280,
        height=140,
        padding=(6, 12),
        spacing=4,
        radius=18,
    )
    assert card.minimumWidth() == 280
    assert card.maximumWidth() == 280
    assert card.minimumHeight() == 140
    assert card.maximumHeight() == 140
    margins = card._root_layout.contentsMargins()  # noqa: SLF001 - layout padding check
    assert (margins.left(), margins.top(), margins.right(), margins.bottom()) == (6, 12, 6, 12)
    assert card._root_layout.spacing() == 4  # noqa: SLF001 - layout spacing check

    card.set_dimensions(min_width=200, max_width=400, min_height=90, max_height=220)
    assert (card.minimumWidth(), card.maximumWidth()) == (200, 400)
    assert (card.minimumHeight(), card.maximumHeight()) == (90, 220)


def test_card_slots_header_actions_content_empty_and_footer(qtbot) -> None:
    card = _make_card(qtbot, orientation="horizontal")
    card.set_header("Game Summary", subtitle="Sicilian Najdorf", icon="chess-king", badge="1-0")
    header_btn = Button("Open")
    card.add_header_action(header_btn)

    body_lbl = Label("Engine depth 22")
    card.set_content(body_lbl)
    card.set_content(body_lbl)  # idempotent re-set must keep container alive
    footer_lbl = Label("Stored locally")
    footer_btn = Button("Export")
    card.set_footer(footer_lbl)
    card.add_footer_action(footer_btn)

    assert card._header_title is not None  # noqa: SLF001 - inspect slot widget
    assert card._header_title.text() == "Game Summary"  # noqa: SLF001 - inspect slot text
    assert card._content_widget is body_lbl  # noqa: SLF001 - verify content slot replacement
    assert card._footer_widget is footer_btn.parentWidget()  # noqa: SLF001 - verify footer slot built

    card.show_empty("No games", action_text="Import PGN")
    assert card._content_widget is not body_lbl  # noqa: SLF001 - empty state replaces body widget

    card.clear_header()
    card.clear_content()
    card.clear_footer()
    assert card._header_widget is None  # noqa: SLF001 - cleared header
    assert card._content_widget is None  # noqa: SLF001 - cleared content
    assert card._footer_widget is None  # noqa: SLF001 - cleared footer


def test_card_hover_animation_property_and_disabled_suppression(qtbot) -> None:
    card = _make_card(qtbot, clickable=True)
    card.resize(240, 100)
    card.show()

    enter = QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10))
    card.enterEvent(enter)
    assert card.hoverProgress == pytest.approx(1.0)

    leave = QEvent(QEvent.Type.Leave)
    card.leaveEvent(leave)
    assert card.hoverProgress == pytest.approx(0.0)

    card.setEnabled(False)
    card.enterEvent(enter)
    assert card.hoverProgress == pytest.approx(0.0)

    static_card = _make_card(qtbot)
    static_card.enterEvent(enter)
    assert static_card.hoverProgress == pytest.approx(0.0)


def test_card_click_double_click_context_menu_and_keyboard(qtbot) -> None:
    clicks: list[str] = []
    double_clicks: list[bool] = []
    menus: list[QPoint] = []

    card = _make_card(
        qtbot,
        clickable=True,
        on_click=lambda: clicks.append("callback"),
    )
    inner_btn = Button("Inner", on_click=lambda: clicks.append("inner"))
    card.set_content(inner_btn)
    card.resize(260, 120)
    card.show()

    card.clicked.connect(lambda: clicks.append("signal"))
    card.double_clicked.connect(lambda: double_clicks.append(True))
    card.context_menu_requested.connect(menus.append)

    # Clicking the interactive inner Button must not fire the outer Card click.
    _click_widget(qtbot, inner_btn)
    assert clicks == ["inner"]

    clicks.clear()
    _click_widget(qtbot, card, QPoint(6, 6))
    assert clicks == ["callback", "signal"]

    qtbot.keyClick(card, Qt.Key.Key_Return)
    qtbot.keyClick(card, Qt.Key.Key_Space)
    assert clicks.count("signal") == 3

    dbl = QMouseEvent(
        QEvent.Type.MouseButtonDblClick,
        QPointF(6, 6),
        QPointF(6, 6),
        Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    card.mouseDoubleClickEvent(dbl)
    assert double_clicks == [True]

    ctx = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(12, 14), QPoint(12, 14))
    card.contextMenuEvent(ctx)
    assert len(menus) == 1


@pytest.mark.parametrize(
    "indicator",
    list(CardSelectionIndicator),
)
def test_card_selection_indicators_and_runtime_toggle(
    qtbot, indicator: CardSelectionIndicator
) -> None:
    selected_events: list[bool] = []
    card = _make_card(
        qtbot,
        title="Selectable",
        selectable=True,
        selection_indicator=indicator,
        on_select=selected_events.append,
    )
    card.resize(260, 120)
    card.show()

    assert not card.is_selected()
    _click_widget(qtbot, card, QPoint(8, 8))
    assert card.is_selected()
    assert card.isChecked()
    assert selected_events == [True]
    assert card.property("selected") is True

    # Clicking internal selection checkbox syncs card selection too.
    if indicator == CardSelectionIndicator.CHECKBOX:
        checkbox = card.findChild(Checkbox)
        assert checkbox is not None
        assert checkbox.isVisible()
        assert checkbox.isChecked()

    card.setChecked(False)
    assert not card.is_selected()
    assert selected_events == [True, False]
    card.repaint()


def test_card_runtime_selectable_and_visual_flags(qtbot) -> None:
    card = _make_card(qtbot, title="Dynamic")
    card.resize(240, 100)
    card.show()

    card.set_selectable(True, indicator=CardSelectionIndicator.CHECKBOX)
    card.set_selected(True)
    cb = card.findChild(Checkbox)
    assert cb is not None
    assert cb.isVisible() and cb.isChecked()

    card.set_selection_indicator(CardSelectionIndicator.CHECK_BADGE)
    assert not cb.isVisible()
    assert card._selection_badge is not None  # noqa: SLF001 - runtime chrome created on demand
    assert card._selection_badge.isVisible()  # noqa: SLF001 - badge visible when selected

    card.set_active(True)
    card.set_accent_stripe(True)
    card.set_elevation(2)
    assert card.property("active") is True
    assert card.property("accentStripe") is True
    assert card.graphicsEffect() is not None
    card.repaint()

    card.set_elevation(0)
    assert card.graphicsEffect() is None


def test_card_group_single_and_multi_modes(qtbot) -> None:
    group = CardGroup(mode="single")
    cards = [
        _make_card(qtbot, card_id="a", title="A"),
        _make_card(qtbot, card_id="b", title="B"),
        _make_card(qtbot, card_id="c", title="C"),
    ]
    for card in cards:
        card.resize(180, 60)
        card.show()
        group.add_card(card)

    changes: list[list[str]] = []
    group.selection_changed.connect(changes.append)

    _click_widget(qtbot, cards[0], QPoint(6, 6))
    assert group.selected_ids() == ["a"]
    _click_widget(qtbot, cards[1], QPoint(6, 6))
    assert group.selected_ids() == ["b"]
    assert not cards[0].is_selected()
    # Re-clicking the active card in single-select keeps it checked.
    _click_widget(qtbot, cards[1], QPoint(6, 6))
    assert group.selected_ids() == ["b"]

    group.set_mode("multi")
    _click_widget(qtbot, cards[0], QPoint(6, 6))
    assert group.selected_ids() == ["a", "b"]

    group.clear_selection()
    assert group.selected_ids() == []
    group.remove_card(cards[2])
    assert [c.card_id for c in group.cards()] == ["a", "b"]
    assert changes[-1] == []


def test_card_list_move_and_drop_reorder(qtbot) -> None:
    card_list = CardList(selection_mode="multi", reorderable=True, spacing=8)
    qtbot.addWidget(card_list)
    for cid in ("first", "second", "third"):
        card_list.add_card(_make_card(qtbot, card_id=cid, title=cid.title()))
    card_list.resize(300, 320)
    card_list.show()

    orders: list[list[str]] = []
    card_list.order_changed.connect(orders.append)

    assert card_list.card_ids() == ["first", "second", "third"]
    assert card_list.move_card("third", 0) is True
    assert card_list.card_ids() == ["third", "first", "second"]
    assert orders[-1] == ["third", "first", "second"]

    # Simulate a drag-and-drop onto the bottom of CardList carrying "third".
    mime = QMimeData()
    mime.setData(CARD_DRAG_MIME, b"third")
    bottom = QPoint(40, card_list.height() - 2)
    enter_ev = QDragEnterEvent(
        bottom, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    )
    move_ev = QDragMoveEvent(
        bottom, Qt.DropAction.MoveAction, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    )
    drop_ev = QDropEvent(
        QPointF(bottom),
        Qt.DropAction.MoveAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    card_list.dragEnterEvent(enter_ev)
    assert enter_ev.isAccepted()
    card_list.dragMoveEvent(move_ev)
    card_list.repaint()
    card_list.dropEvent(drop_ev)
    assert drop_ev.isAccepted()
    assert card_list.card_ids() == ["first", "second", "third"]

    card_list.dragLeaveEvent(QDragLeaveEvent())
    card_list.set_selected_ids(["first", "third"])
    assert card_list.selected_ids() == ["first", "third"]


def test_card_list_drag_opens_animated_gap_and_settles(qtbot, monkeypatch) -> None:
    monkeypatch.setattr(Motion, "should_animate", lambda **_kwargs: True)
    card_list = CardList(selection_mode="single", reorderable=True, spacing=8)
    qtbot.addWidget(card_list)
    cards = [
        _make_card(qtbot, card_id=cid, size=CardSize.COMPACT, title=cid.title())
        for cid in ("one", "two", "three")
    ]
    for card in cards:
        card_list.add_card(card)
    card_list.resize(320, 260)
    card_list.show()

    card_list._on_card_drag_started("one")  # noqa: SLF001 - start drag lifecycle
    assert cards[0].isHidden()
    bottom = card_list._resting_rects[2].bottom() - 2  # noqa: SLF001 - target below last card
    card_list._update_drop_target(QPointF(40, bottom))  # noqa: SLF001 - hover target
    assert card_list._offset_animation is not None  # noqa: SLF001 - animation running
    qtbot.waitUntil(lambda: card_list._offsets[1] < 0.0 and card_list._offsets[2] < 0.0, timeout=1000)  # noqa: SLF001 - siblings shifted up
    assert card_list._gap_rect() is not None  # noqa: SLF001 - insertion gap opened

    # Cancelled drag restores visibility and settles offsets smoothly to zero.
    card_list._on_card_drag_finished("one")  # noqa: SLF001 - cancel drag outside
    qtbot.waitUntil(lambda: card_list._offsets == [0.0, 0.0, 0.0], timeout=1000)  # noqa: SLF001 - settled offsets
    assert not cards[0].isHidden()


def test_card_list_remove_clear_and_group_disconnect(qtbot) -> None:
    card_list = CardList(selection_mode="multi", reorderable=True)
    qtbot.addWidget(card_list)
    a = Card(card_id="a", title="A")
    b = Card(card_id="b", title="B")
    card_list.add_card(a)
    card_list.add_card(b)
    card_list.set_selected_ids(["a", "b"])
    card_list.remove_card(a)
    assert card_list.card_ids() == ["b"]
    assert card_list.selected_ids() == ["b"]

    card_list.clear()
    assert card_list.card_ids() == []
    assert card_list.selected_ids() == []

    # Removed card in standalone CardGroup must no longer mutate group state.
    standalone = _make_card(qtbot, card_id="s", title="S")
    standalone.resize(160, 60)
    standalone.show()
    group = CardGroup(mode="single")
    group.add_card(standalone)
    group.remove_card(standalone)
    _click_widget(qtbot, standalone, QPoint(6, 6))
    assert group.selected_ids() == []


def test_card_refresh_styles_across_theme_switch(qtbot) -> None:
    previous_mode = ThemeManager.mode()
    try:
        card = _make_card(qtbot, title="Theme Switch", variant=CardVariant.ELEVATED)
        card.resize(240, 100)
        card.show()
        ThemeManager.set_mode("light")
        card.refresh_styles()
        light_surface, _ = card._surface_colors()  # noqa: SLF001 - inspect resolved theme fill
        card.repaint()
        ThemeManager.set_mode("dark")
        card.refresh_styles()
        dark_surface, _ = card._surface_colors()  # noqa: SLF001 - inspect resolved theme fill
        card.repaint()
        assert light_surface != dark_surface
    finally:
        ThemeManager.set_mode(previous_mode)


def test_card_click_selection_color_and_focus_border(qtbot, monkeypatch) -> None:
    clicks: list[bool] = []
    toggled: list[bool] = []
    card = _make_card(
        qtbot,
        title="CustomTint",
        clickable=True,
        selectable=True,
        selection_color="#22C55E",
        on_click=lambda: clicks.append(True),
        on_select=toggled.append,
    )
    card.resize(200, 72)
    card.show()

    monkeypatch.setattr(card, "hasFocus", lambda: True)
    focus_color, focus_width = card._border_style(QColor("#F59E0B"))  # noqa: SLF001 - inspect border token
    card.repaint()
    assert focus_width == 1.75
    assert focus_color.name().lower() == QColor(Styles.COLOR_TEXT_PRIMARY).name().lower()
    monkeypatch.undo()

    card.click()
    assert clicks == [True]
    assert toggled == [True]
    assert card.isChecked() is True
    sel_color, _ = card._border_style(QColor("#F59E0B"))  # noqa: SLF001 - inspect border token
    assert sel_color.name().lower() == "#22c55e"

    card.set_selection_color("#A855F7")
    updated_color, _ = card._border_style(QColor("#F59E0B"))  # noqa: SLF001 - inspect border token
    assert updated_color.name().lower() == "#a855f7"
