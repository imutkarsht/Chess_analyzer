"""
Empty-state Welcome & Project Hub panel for Chess Analyzer Pro.
Displayed on the right half of the main window when no game is loaded.
"""
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    ABOUT_URL,
    APP_VERSION,
    GITHUB_REPO_URL,
    WEBSITE_URL,
)
from src.gui.components.controls.button import Button, ButtonSize, ButtonVariant
from src.gui.components.dialogs import open_feedback_dialog
from src.gui.components.display.icon_label import IconLabel
from src.gui.components.display.label import Label
from src.gui.theme import ThemeManager
from src.gui.theme.typography import TextRole, TextTone
from src.gui.utils.assets import app_logo_path
from src.gui.utils.links import open_url
from src.i18n import tr


class WelcomePanel(QFrame):
    """
    Centered empty-state panel shown on the right half of the split UI when no
    chess game is loaded. Introduces the app, shows the version, appeals for
    open-source support, and links to community pages and feedback dialogs.

    Visual hierarchy:
      1. App identity  — logo + title + neutral badges
      2. Description   — short, readable paragraph
      3. One outlined CTA — Star on GitHub
      4. One hollow CTA — Rate & Review
      5. Four text links — quiet utility actions in a single row
    No element uses a solid accent fill, so the panel never competes with the
    board's Load Game button for attention.
    """

    CARD_WIDTH = 460
    CTA_HEIGHT = 42       # Apple minimum touch target
    TONAL_HEIGHT = 38
    UTIL_HEIGHT = 28

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("WelcomePanel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._all_buttons: list[Button] = []
        self._setup_ui()

        ThemeManager.instance().theme_changed.connect(lambda _: self.refresh_styles())
        ThemeManager.instance().accent_changed.connect(lambda _: self.refresh_styles())
        self.refresh_styles()

    def _setup_ui(self) -> None:
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(24, 24, 24, 24)
        root_layout.setSpacing(0)

        self.card = QWidget()
        self.card.setObjectName("WelcomeCard")
        self.card.setFixedWidth(self.CARD_WIDTH)
        self.card.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Minimum)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(0, 0, 0, 0)
        card_layout.setSpacing(0)

        # ── Logo ──────────────────────────────────────────────────────────
        self.logo_label = IconLabel(size=72)
        logo_path = app_logo_path()
        if os.path.exists(logo_path):
            self.logo_label.set_icon(QIcon(logo_path))
        card_layout.addWidget(
            self.logo_label,
            0,
            Qt.AlignmentFlag.AlignCenter,
        )
        card_layout.addSpacing(12)

        # ── Title ─────────────────────────────────────────────────────────
        self.title_label = Label(tr("app.name"), role=TextRole.PAGE_TITLE)
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.title_label)
        card_layout.addSpacing(6)

        # ── Metadata line ─────────────────────────────────────────────────
        self.meta_label = Label(
            tr("welcome.meta", version=APP_VERSION),
            role=TextRole.MICRO,
            weight=500,
            tone=TextTone.SECONDARY,
        )
        self.meta_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.meta_label)
        card_layout.addSpacing(16)

        # ── Description ───────────────────────────────────────────────────
        self.desc_label = Label(
            tr("welcome.description"),
            role=TextRole.BODY_LARGE,
            tone=TextTone.PRIMARY,
            wrap=True,
        )
        self.desc_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(self.desc_label)
        card_layout.addSpacing(24)

        # ── Divider ───────────────────────────────────────────────────────
        self.divider = QFrame()
        self.divider.setObjectName("WelcomeDivider")
        self.divider.setFrameShape(QFrame.Shape.HLine)
        self.divider.setFrameShadow(QFrame.Shadow.Plain)
        self.divider.setFixedHeight(1)
        card_layout.addWidget(self.divider)
        card_layout.addSpacing(20)

        # ── Outlined CTA: Star on GitHub ───────────────────────────────────
        self.btn_github = Button(
            tr("welcome.action.star_github"),
            ButtonVariant.OUTLINED,
            icon="fa5b.github",
            full_width=True,
            tooltip=tr("welcome.action.star_github_tooltip"),
            on_click=self._open_github,
        )
        self._all_buttons.append(self.btn_github)
        card_layout.addWidget(self.btn_github)
        card_layout.addSpacing(8)

        # ── Hollow CTA: Rate & Review (neutral, readable) ─────────────────
        self.btn_review = Button(
            tr("welcome.action.rate_review"),
            ButtonVariant.HOLLOW,
            icon="star",
            full_width=True,
            tooltip=tr("welcome.action.rate_review_tooltip"),
            on_click=self._open_review,
        )
        self._all_buttons.append(self.btn_review)
        card_layout.addWidget(self.btn_review)
        card_layout.addSpacing(20)

        # ── Utility links (text-only, one row) ─────────────────────────────
        links = QHBoxLayout()
        links.setContentsMargins(0, 0, 0, 0)
        links.setSpacing(6)
        links.addStretch(1)

        util_specs = [
            (
                tr("welcome.link.report_issue"),
                "bug",
                tr("welcome.link.report_issue_tooltip"),
                lambda: open_feedback_dialog(self, initial_tab="bug"),
            ),
            (
                tr("welcome.link.suggest_feature"),
                "lightbulb",
                tr("welcome.link.suggest_feature_tooltip"),
                lambda: open_feedback_dialog(self, initial_tab="feature"),
            ),
            (
                tr("welcome.link.about"),
                "info-circle",
                tr("welcome.link.about_tooltip"),
                self._open_about,
            ),
            (
                tr("welcome.link.website"),
                "globe",
                tr("welcome.link.website_tooltip"),
                self._open_website,
            ),
        ]
        util_buttons = []
        for label, icon, tooltip, cb in util_specs:
            btn = Button(
                label,
                ButtonVariant.LINK,
                icon=icon,
                size=ButtonSize.SM,
                tooltip=tooltip,
                on_click=cb,
            )
            self._all_buttons.append(btn)
            util_buttons.append(btn)
            links.addWidget(btn)

        links.addStretch(1)
        card_layout.addLayout(links)

        self.btn_issue, self.btn_feature, self.btn_about, self.btn_website = util_buttons
        self._sync_button_heights()

        # Center the card using stretches — preserves correct word-wrap heights.
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)
        row.addWidget(self.card)
        row.addStretch(1)

        root_layout.addStretch(1)
        root_layout.addLayout(row)
        root_layout.addStretch(1)

    def _sync_button_heights(self) -> None:
        button_floors = (
            (self.btn_github, self.CTA_HEIGHT),
            (self.btn_review, self.TONAL_HEIGHT),
            *((btn, self.UTIL_HEIGHT) for btn in (self.btn_issue, self.btn_feature, self.btn_about, self.btn_website)),
        )
        for btn, base_h in button_floors:
            btn.refresh_styles()
            btn.setMinimumHeight(max(ThemeManager.scaled_px(base_h), btn.minimumHeight()))

    def refresh_styles(self) -> None:
        """Panel chrome is global; buttons self-refresh on theme signals."""
        self._sync_button_heights()
        self.style().unpolish(self)
        self.style().polish(self)
        self.card.style().unpolish(self.card)
        self.card.style().polish(self.card)
        self.divider.style().unpolish(self.divider)
        self.divider.style().polish(self.divider)

    # ── Action callbacks ──────────────────────────────────────────────────
    def _open_github(self) -> None:
        open_url(GITHUB_REPO_URL)

    def _open_review(self) -> None:
        from src.gui.dialogs.review_prompt_dialog import open_review_prompt

        open_review_prompt(self, games_count=0)

    def _open_about(self) -> None:
        open_url(ABOUT_URL)

    def _open_website(self) -> None:
        open_url(WEBSITE_URL)
