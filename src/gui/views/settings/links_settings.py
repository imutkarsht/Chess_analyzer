"""About, links, and update actions."""

import os

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.constants import (
    APP_VERSION,
    AUTHOR_EMAIL,
    AUTHOR_LINKEDIN_URL,
    AUTHOR_NAME,
    GITHUB_REPO_URL,
    LICENSE_URL,
    NOTICES_URL,
    WEBSITE_URL,
)
from src.gui.components import (
    Button,
    ButtonVariant,
    IconLabel,
    Label,
    StatusBadge,
    TextRole,
    TextTone,
)
from src.gui.styles import Styles
from src.gui.utils.assets import app_logo_path
from src.gui.utils.links import open_url
from src.gui.views.settings.background_card import BackgroundTaskCard
from src.i18n import tr

LINK_COLUMNS = 4


class LinksSettings(BackgroundTaskCard):
    """Project information, links, and update actions."""

    def __init__(self, parent=None):
        super().__init__(tr("settings.links.title"), parent)
        self._link_icons: list[tuple[QWidget, str]] = []
        self.setup_ui()
        self.register_busy_widgets(self.update_btn)

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 0)
        layout.setSpacing(22)

        layout.addWidget(self._build_brand_header())
        layout.addWidget(self._build_links_section())
        layout.addWidget(self._build_footer())
        layout.addStretch(1)
        self.refresh_styles()

    # ------------------------------------------------------------------
    # Layout sections
    # ------------------------------------------------------------------
    def _section_title(self, text: str) -> Label:
        return Label(text, role=TextRole.BODY_LARGE, weight=600)

    def _build_brand_header(self) -> QWidget:
        brand = QWidget()
        Styles.apply_transparent(brand)
        brand_layout = QHBoxLayout(brand)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.setSpacing(16)

        self.logo_label = IconLabel(size=64)
        logo_path = app_logo_path()
        if os.path.exists(logo_path):
            self.logo_label.set_icon(logo_path)
        brand_layout.addWidget(self.logo_label, 0, Qt.AlignmentFlag.AlignTop)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(3)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self.title_label = Label(
            tr("settings.links.app_name"),
            role=TextRole.DIALOG_TITLE,
            weight=700,
        )
        title_row.addWidget(self.title_label)

        self.version_badge = StatusBadge(
            f"v{APP_VERSION}",
            "neutral",
            font_size=11,
            padding="2px 8px",
            radius=9,
        )
        title_row.addWidget(self.version_badge)

        title_row.addStretch(1)
        text_col.addLayout(title_row)

        self.tagline_label = Label(
            tr("settings.links.tagline"),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        text_col.addWidget(self.tagline_label)

        brand_layout.addLayout(text_col, 1)
        return brand

    def _build_links_section(self) -> QWidget:
        section = QWidget()
        Styles.apply_transparent(section)
        layout = QVBoxLayout(section)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        layout.addWidget(self._section_title(tr("settings.links.section_links")))

        self.website_btn = self._make_link(
            tr("settings.links.website"),
            "globe",
            self.open_website,
            tr("settings.links.website_tooltip"),
        )
        self.docs_btn = self._make_link(
            tr("settings.links.docs"),
            "book",
            self.open_docs,
            tr("settings.links.docs_tooltip"),
        )
        self.github_btn = self._make_link(
            tr("settings.links.github"),
            "fa5b.github",
            self.open_github,
            tr("settings.links.github_tooltip"),
        )
        self.releases_btn = self._make_link(
            tr("settings.links.releases"),
            "download",
            self.open_releases,
            tr("settings.links.releases_tooltip"),
        )
        self.feedback_btn = self._make_link(
            tr("settings.links.feedback"),
            "bug",
            self.open_feedback,
            tr("settings.links.feedback_tooltip"),
        )
        self.suggest_btn = self._make_link(
            tr("settings.links.suggest"),
            "lightbulb",
            self.open_suggest_feature,
            tr("settings.links.suggest_tooltip"),
        )
        self.update_btn = self._make_link(
            tr("settings.links.updates"),
            "sync-alt",
            self.check_for_updates,
            tr("settings.links.updates_tooltip"),
        )
        self.rate_btn = self._make_link(
            tr("settings.links.rate"),
            "star",
            self.open_review,
            tr("settings.links.rate_tooltip"),
        )

        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(2)
        for index, button in enumerate(
            (
                self.website_btn,
                self.docs_btn,
                self.github_btn,
                self.releases_btn,
                self.feedback_btn,
                self.suggest_btn,
                self.update_btn,
                self.rate_btn,
            )
        ):
            grid.addWidget(button, index // LINK_COLUMNS, index % LINK_COLUMNS)
        grid.setColumnStretch(LINK_COLUMNS, 1)
        layout.addLayout(grid)
        return section

    def _build_footer(self) -> QWidget:
        footer = QWidget()
        Styles.apply_transparent(footer)
        layout = QVBoxLayout(footer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        creator_row = QHBoxLayout()
        creator_row.setContentsMargins(0, 0, 0, 0)
        creator_row.setSpacing(10)
        self.creator_label = Label(
            tr("settings.links.created_by", author=AUTHOR_NAME),
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
        )
        creator_row.addWidget(self.creator_label)
        self.author_linkedin_btn = self._make_link(
            tr("settings.links.linkedin"),
            "fa5b.linkedin",
            self.open_author_linkedin,
            tr("settings.links.linkedin_tooltip"),
        )
        self.author_email_btn = self._make_link(
            tr("settings.links.contact"),
            "envelope",
            self.open_author_email,
            tr("settings.links.contact_tooltip"),
        )
        creator_row.addWidget(self.author_linkedin_btn)
        creator_row.addWidget(self.author_email_btn)
        creator_row.addStretch(1)
        layout.addLayout(creator_row)

        self.license_note = Label(
            tr("settings.links.copyright"),
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
            wrap=True,
        )

        license_row = QHBoxLayout()
        license_row.setContentsMargins(0, 0, 0, 0)
        license_row.setSpacing(10)
        license_row.addWidget(self.license_note)
        self.license_btn = self._make_link(
            tr("settings.links.licence"),
            "file-alt",
            self.open_license,
            tr("settings.links.licence_tooltip"),
        )
        self.notices_btn = self._make_link(
            tr("settings.links.notices"),
            "list",
            self.open_notices,
            tr("settings.links.notices_tooltip"),
        )
        license_row.addWidget(self.license_btn)
        license_row.addWidget(self.notices_btn)
        license_row.addStretch(1)
        layout.addLayout(license_row)
        return footer

    def _make_link(
        self, text: str, icon_name: str, callback, tooltip: str
    ) -> QWidget:
        button = Button(
            text,
            ButtonVariant.LINK,
            icon=icon_name,
            align="left",
            tooltip=tooltip,
            on_click=callback,
            parent=self,
        )
        self._link_icons.append((button, icon_name))
        return button

    # ------------------------------------------------------------------
    # Styling
    # ------------------------------------------------------------------
    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        for button, _icon_name in self._link_icons:
            button.refresh_styles()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _open(self, url: str):
        open_url(url)

    def open_website(self):
        self._open(WEBSITE_URL)

    def open_docs(self):
        self._open(f"{WEBSITE_URL}/docs")

    def open_github(self):
        self._open(GITHUB_REPO_URL)

    def open_license(self):
        self._open(LICENSE_URL)

    def open_notices(self):
        self._open(NOTICES_URL)

    def open_releases(self):
        self._open(f"{WEBSITE_URL}/releases")

    def open_author_linkedin(self):
        self._open(AUTHOR_LINKEDIN_URL)

    def open_author_email(self):
        self._open(f"mailto:{AUTHOR_EMAIL}")

    def open_feedback(self):
        from src.gui.components import open_feedback_dialog

        open_feedback_dialog(self, initial_tab="bug")

    def open_suggest_feature(self):
        from src.gui.components import open_feedback_dialog

        open_feedback_dialog(self, initial_tab="feature")

    def open_review(self):
        from src.gui.dialogs.review_prompt_dialog import open_review_prompt

        open_review_prompt(self, games_count=0)

    def check_for_updates(self):
        """Manually check for updates without blocking the UI thread."""
        from src.backend.updater.update_checker import APP_VERSION, UpdateChecker

        self.update_btn.setText(tr("settings.links.checking_updates"))
        self.run_task(
            UpdateChecker.check_for_updates,
            lambda info: self._on_update_checked(info, APP_VERSION),
            self._on_update_failed,
            loading_message=tr("settings.links.checking_updates_loading"),
        )

    def _on_update_checked(self, update_info, app_version: str) -> None:
        self._reset_update_button()
        if update_info.available:
            from src.gui.dialogs import open_update_overlay

            open_update_overlay(update_info, self)
        else:
            self._toast(tr("settings.links.up_to_date", version=app_version))

    def _on_update_failed(self, message: str) -> None:
        self._reset_update_button()
        self._toast(tr("settings.links.update_failed", error=message), "error")

    def _reset_update_button(self) -> None:
        self.update_btn.setText(tr("settings.links.updates"))
        self.update_btn.refresh_styles()

    def set_advanced_visible(self, visible):
        pass
