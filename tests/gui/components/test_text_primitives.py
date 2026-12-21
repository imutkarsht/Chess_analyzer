# SPDX-License-Identifier: GPL-3.0-only
"""Shared icon, rich-text/link, and badge primitives."""

import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap

from src.gui.components import (
    Avatar,
    BadgeVariant,
    ChipLabel,
    ClockLabel,
    ColorLabel,
    ElidedLabel,
    EngineScoreBadge,
    IconLabel,
    LinkLabel,
    RichTextLabel,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles


def test_icon_label_uses_a_pixmap_and_falls_back_to_glyph(qtbot):
    pixmap = QPixmap(8, 8)
    pixmap.fill(Qt.GlobalColor.white)
    label = IconLabel(pixmap, size=16)
    qtbot.addWidget(label)
    assert not label.pixmap().isNull()

    missing = IconLabel("definitely.not.an.icon", size=16, fallback="?")
    qtbot.addWidget(missing)
    assert missing.text() == "?"


def test_rich_text_label_keeps_html_format(qtbot):
    label = RichTextLabel("<b>White</b>", role=TextRole.BODY)
    qtbot.addWidget(label)

    assert label.textFormat() is Qt.TextFormat.RichText
    assert label.text() == "<b>White</b>"
    assert label.styleSheet() == ""


def test_link_label_builds_an_external_link(qtbot):
    link = LinkLabel("https://example.com/game", "View game")
    qtbot.addWidget(link)

    assert link.openExternalLinks() is True
    assert 'href="https://example.com/game"' in link.text()
    assert "View game" in link.text()
    assert Styles.COLOR_ACCENT.lower() in link.text().lower()


def test_link_label_uses_the_shared_tone_resolver(qtbot, monkeypatch):
    monkeypatch.setattr(
        Styles,
        "get_tone_color",
        classmethod(lambda cls, tone: "#123456"),
    )
    link = LinkLabel("https://example.com", "Example")
    qtbot.addWidget(link)

    assert "#123456" in link.text().lower()


def test_status_badge_variants_are_exposed(qtbot):
    badges = [
        StatusBadge("Win", TextTone.RESULT_WIN),
        StatusBadge("Win", TextTone.RESULT_WIN, variant=BadgeVariant.OUTLINE),
        StatusBadge("Win", TextTone.RESULT_WIN, variant=BadgeVariant.SOLID),
        StatusBadge("⌘O", TextTone.MUTED, variant=BadgeVariant.QUIET),
    ]
    for badge in badges:
        qtbot.addWidget(badge)

    assert [badge.variant for badge in badges] == [
        BadgeVariant.TONAL,
        BadgeVariant.OUTLINE,
        BadgeVariant.SOLID,
        BadgeVariant.QUIET,
    ]

    badges[1].set_tone(TextTone.BEST)
    assert badges[1].tone == TextTone.BEST.value


def test_status_badge_text_and_tone_update_independently(qtbot):
    badge = StatusBadge("0 Brilliancies", tone="neutral")
    qtbot.addWidget(badge)

    badge.set_text("2 Brilliancies")
    badge.set_tone("brilliant")

    assert badge.text() == "2 Brilliancies"
    assert badge.tone == "brilliant"


def test_unknown_tone_is_rejected(qapp):
    with pytest.raises(ValueError):
        StatusBadge("Bad", tone="banana")

    badge = StatusBadge("Fine")
    with pytest.raises(ValueError):
        badge.set_tone("banana")


def test_elided_label_exposes_full_text_only_while_elided(qtbot, qapp):
    label = ElidedLabel("Najdorf Variation, English Attack", role=TextRole.BODY)
    qtbot.addWidget(label)

    label.resize(80, 24)
    label.show()
    qapp.processEvents()

    assert label.text() != label.full_text
    assert label.toolTip() == label.full_text

    label.resize(500, 24)
    qapp.processEvents()

    assert label.text() == label.full_text
    assert label.toolTip() == ""


def test_elided_label_can_disable_its_tooltip(qtbot, qapp):
    label = ElidedLabel(
        "Najdorf Variation, English Attack",
        role=TextRole.BODY,
        tooltip_when_elided=False,
    )
    qtbot.addWidget(label)
    label.resize(80, 24)
    label.show()
    qapp.processEvents()

    assert label.text() != label.full_text
    assert label.toolTip() == ""


def test_elided_label_refreshes_on_text_change(qtbot, qapp):
    label = ElidedLabel("Short", role=TextRole.BODY)
    qtbot.addWidget(label)
    label.resize(80, 24)
    label.show()
    qapp.processEvents()

    label.setText("A much longer label that cannot fit in eighty pixels")
    qapp.processEvents()

    assert label.text() != label.full_text
    assert label.toolTip() == label.full_text


def test_elided_label_refreshes_when_the_font_grows(qtbot, qapp):
    label = ElidedLabel("Short", role=TextRole.BODY)
    qtbot.addWidget(label)
    label.resize(60, 24)
    label.show()
    qapp.processEvents()

    assert label.text() == label.full_text
    assert label.toolTip() == ""

    # A local sheet overrides any app-level typography rule in the test session.
    label.setStyleSheet("QLabel { font-size: 36px; }")
    qapp.processEvents()

    assert label.text() != label.full_text
    assert label.toolTip() == label.full_text


def test_elided_label_minimum_width_does_not_force_overflow(qtbot):
    """Elided labels report natural sizeHint but stay shrinkable via minimumSizeHint."""
    label = ElidedLabel(
        "Play or paste a line to view opening classification and explorer stats.",
        role=TextRole.BODY,
    )
    qtbot.addWidget(label)

    assert label.sizeHint().width() > label.minimumSizeHint().width()
    assert label.minimumSizeHint().width() < 120


def test_color_label_keeps_data_colours_out_of_the_tone_system(qtbot):
    label = ColorLabel("12", "#e67e22", role=TextRole.BODY, size=12, weight=700)
    qtbot.addWidget(label)

    assert "#e67e22" in label.styleSheet()
    label.set_color("#3498db")
    assert "#3498db" in label.styleSheet()
    assert label.property("textWeight") == "700"


def test_chip_label_owns_its_colours_and_optional_margin(qtbot):
    chip = ChipLabel(
        "♟³",
        foreground="#111111",
        background="#f0f0f0",
        font_size=26,
        padding="1px 6px",
        margin_right=4,
    )
    qtbot.addWidget(chip)

    qss = chip.styleSheet()
    assert "#111111" in qss
    assert "#f0f0f0" in qss
    assert "font-size: 26px" in qss
    assert "margin-right: 4px" in qss


def test_clock_label_applies_the_digital_clock_style(qtbot):
    clock = ClockLabel(compact=True)
    qtbot.addWidget(clock)
    clock.set_clock(
        "9.4",
        background=Styles.COLOR_BLUNDER,
        foreground="#FFFFFF",
        border=Styles.COLOR_BLUNDER,
    )

    assert clock.text() == "9.4"
    assert Styles.COLOR_BLUNDER in clock.styleSheet()
    assert "font-family" in clock.styleSheet()


def test_engine_score_badge_tracks_the_line_payload(qtbot):
    from types import SimpleNamespace

    badge = EngineScoreBadge()
    qtbot.addWidget(badge)
    line = SimpleNamespace(score_text="+1.20", cp=120, mate=None)

    badge.set_line(line)
    assert badge.text() == "+1.20"
    assert "monospace" in badge.styleSheet()

    badge.clear()
    assert badge.text() == ""


def test_icon_label_can_scale_with_its_own_geometry(qtbot):
    pixmap = QPixmap(10, 10)
    pixmap.fill(Qt.GlobalColor.white)
    label = IconLabel(pixmap, size=10, fixed_size=False, scaled=True)
    qtbot.addWidget(label)

    label.resize(40, 40)
    assert label.hasScaledContents() is True
    assert label.size().width() == 40
    assert not label.pixmap().isNull()


def test_avatar_switches_between_image_and_initials(qtbot):
    avatar = Avatar(44)
    qtbot.addWidget(avatar)
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.white)

    avatar.set_content(pixmap)
    assert avatar.text() == ""
    assert not avatar.pixmap().isNull()

    avatar.set_content(None, "AB")
    assert avatar.text() == "AB"
    assert Styles.COLOR_ACCENT in avatar.styleSheet()
    assert "border-radius: 22px" in avatar.styleSheet()
