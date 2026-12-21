import os

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.constants import DEFAULT_ACCENT, DEFAULT_BOARD_THEME, PROVIDERS
from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardSize,
    CardVariant,
    IconLabel,
    Input,
    InputSize,
    Label,
    LinkLabel,
    ProgressBar,
    Select,
    TextRole,
    TextTone,
)
from src.gui.icons import HAS_QTAWESOME
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.utils.assets import app_logo_path
from src.i18n import tr


def _apply_min_height(button: Button, base_height: int) -> None:
    """Apply a text-scale-aware height floor without clipping tall scripts."""
    button.setMinimumHeight(max(ThemeManager.scaled_px(base_height), button.minimumHeight()))

_PROVIDER_LABEL_FNS = {
    "groq": lambda: tr("settings.api.provider.groq"),
    "openai": lambda: tr("settings.api.provider.openai"),
    "lmstudio": lambda: tr("settings.api.provider.lmstudio"),
    "minimax": lambda: tr("settings.api.provider.minimax"),
    "custom": lambda: tr("settings.api.provider.custom"),
}

_PROVIDER_KEY_PH_FNS = {
    "lmstudio": lambda: tr("settings.api.provider.lmstudio.key_placeholder"),
    "minimax": lambda: tr("settings.api.provider.minimax.key_placeholder"),
    "custom": lambda: tr("settings.api.provider.custom.key_placeholder"),
}

_PROVIDER_MODEL_PH_FNS = {
    "custom": lambda: tr("settings.api.provider.custom.model_placeholder"),
}


def _wizard_card(
    object_name: str,
    *,
    padding: int | tuple[int, int] = 16,
    spacing: int = 10,
) -> Card:
    """Create one uniform setup-wizard surface card."""
    card = Card(
        variant=CardVariant.DEFAULT,
        size=CardSize.MD,
        padding=padding,
        spacing=spacing,
        radius=10,
        object_name=object_name,
    )
    card.body_layout.setSpacing(spacing)
    return card


def build_gatekeeper_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(60, 60, 60, 40)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

    wizard.gatekeeper_label = Label("", role=TextRole.SECTION_TITLE)
    wizard.gatekeeper_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(wizard.gatekeeper_label)

    wizard.gatekeeper_detail = Label(
        "", role=TextRole.BODY, tone=TextTone.SECONDARY, wrap=True
    )
    wizard.gatekeeper_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(wizard.gatekeeper_detail)

    wizard.gatekeeper_timer = QTimer(wizard)
    wizard.gatekeeper_timer.setSingleShot(True)
    wizard.gatekeeper_timer.timeout.connect(lambda: wizard._show_page(1))
    return page


def build_welcome_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(60, 40, 60, 40)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.setSpacing(20)

    layout.addStretch(1)

    logo_path = app_logo_path()
    if os.path.exists(logo_path):
        logo_label = IconLabel(logo_path, size=110)
        layout.addWidget(logo_label, 0, Qt.AlignmentFlag.AlignCenter)

    title = Label(tr("wizard.welcome.title"), role=TextRole.PAGE_TITLE)
    title.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(title)

    subtitle = Label(
        tr("wizard.welcome.subtitle"),
        role=TextRole.BODY,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(subtitle)

    btn_space = QWidget()
    btn_space.setFixedHeight(12)
    layout.addWidget(btn_space)

    wizard.get_started_btn = Button(
        tr("wizard.welcome.get_started"),
        ButtonVariant.PRIMARY,
        size=ButtonSize.LG,
        on_click=lambda: wizard._go_to(2),
    )
    _apply_min_height(wizard.get_started_btn, 44)
    layout.addWidget(wizard.get_started_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    layout.addStretch(1)
    return page


def build_profile_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(50, 30, 50, 30)
    layout.setSpacing(10)

    heading = Label(tr("wizard.profile.title"), role=TextRole.SECTION_TITLE)
    layout.addWidget(heading)

    helper = Label(
        tr("wizard.profile.subtitle"),
        role=TextRole.BODY,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    layout.addWidget(helper)

    # Card container
    card = _wizard_card("profileCard", padding=16, spacing=10)
    card_layout = card.body_layout

    # Chess.com
    lbl = Label(tr("wizard.profile.chesscom_label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(lbl)
    wizard.chesscom_input = Input(
        placeholder=tr("settings.integrations.chesscom.username_placeholder"),
        size=InputSize.LG,
    )
    wizard.chesscom_input.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    card_layout.addWidget(wizard.chesscom_input)

    # Lichess
    lbl = Label(tr("wizard.profile.lichess_label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(lbl)
    wizard.lichess_input = Input(
        placeholder=tr("settings.integrations.lichess.username_placeholder"),
        size=InputSize.LG,
    )
    wizard.lichess_input.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    card_layout.addWidget(wizard.lichess_input)

    # Lichess Token
    tok_row = QHBoxLayout()
    lbl = Label(tr("wizard.profile.lichess_token_label"), role=TextRole.BODY, weight=600)
    tok_row.addWidget(lbl)
    tok_row.addStretch()

    wizard.lichess_tok_link = LinkLabel()
    wizard._update_lichess_tok_link()
    tok_row.addWidget(wizard.lichess_tok_link)
    card_layout.addLayout(tok_row)

    wizard.lichess_token_input = Input(
        placeholder=tr("wizard.profile.token_placeholder"),
        size=InputSize.LG,
        password=True,
    )
    wizard.lichess_token_input.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    card_layout.addWidget(wizard.lichess_token_input)

    hint = Label(
        tr("settings.integrations.lichess.token_hint"),
        role=TextRole.MICRO,
        tone=TextTone.MUTED,
        wrap=True,
    )
    card_layout.addWidget(hint)

    layout.addWidget(card)
    layout.addStretch()
    page._on_show = lambda: wizard.chesscom_input.setFocus()
    return page


def build_appearance_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(50, 30, 50, 30)
    layout.setSpacing(10)

    heading = Label(tr("wizard.appearance.title"), role=TextRole.SECTION_TITLE)
    layout.addWidget(heading)

    helper = Label(
        tr("wizard.appearance.subtitle"),
        role=TextRole.BODY,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    layout.addWidget(helper)

    card = _wizard_card("appearanceCard", padding=16, spacing=12)
    card_layout = card.body_layout

    # App theme mode (Dark / Light / System)
    mode_lbl = Label(tr("wizard.appearance.app_theme"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(mode_lbl)

    wizard.wizard_theme_mode_combo = Select()
    wizard.wizard_theme_mode_combo.addItem(tr("wizard.appearance.theme_system"), "system")
    wizard.wizard_theme_mode_combo.addItem(tr("wizard.appearance.theme_dark"), "dark")
    wizard.wizard_theme_mode_combo.addItem(tr("wizard.appearance.theme_light"), "light")
    wizard.wizard_theme_mode_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    wizard.wizard_theme_mode_combo.currentIndexChanged.connect(lambda: _on_theme_mode_changed(wizard))
    card_layout.addWidget(wizard.wizard_theme_mode_combo)

    theme_lbl = Label(tr("settings.board_theme.label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(theme_lbl)
    wizard.wizard_theme_combo = Select()
    wizard.wizard_theme_combo.addItems(list(Styles.BOARD_THEMES.keys()))
    wizard.wizard_theme_combo.setCurrentText(DEFAULT_BOARD_THEME)
    wizard.wizard_theme_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    card_layout.addWidget(wizard.wizard_theme_combo)

    accent_lbl = Label(tr("wizard.appearance.accent_color"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(accent_lbl)

    accent_row = QHBoxLayout()
    wizard.wizard_accent_btn = Button(
        variant=ButtonVariant.FILLED,
        align="left",
        on_click=lambda: _pick_accent_color(wizard),
    )
    _apply_min_height(wizard.wizard_accent_btn, 38)
    accent_row.addWidget(wizard.wizard_accent_btn, 1)

    # Reset button
    wizard.wizard_reset_accent_btn = Button(
        tr("wizard.appearance.reset_accent_btn"),
        ButtonVariant.FILLED,
        on_click=lambda: _reset_accent_color(wizard),
    )
    _apply_min_height(wizard.wizard_reset_accent_btn, 38)
    accent_row.addWidget(wizard.wizard_reset_accent_btn)

    card_layout.addLayout(accent_row)
    layout.addWidget(card)

    wizard.wizard_accent_color = DEFAULT_ACCENT
    wizard.wizard_accent_mode = "system"
    _apply_accent_button_style(wizard, wizard.wizard_accent_color, wizard.wizard_accent_mode)
    layout.addStretch()
    return page


def _on_theme_mode_changed(wizard):
    idx = wizard.wizard_theme_mode_combo.currentIndex()
    mode = wizard.wizard_theme_mode_combo.itemData(idx) or "system"
    wizard.settings["theme_mode"] = mode
    from src.gui.theme import ThemeManager
    ThemeManager.set_theme_mode(mode)
    wizard.refresh_accent()


def _pick_accent_color(wizard):
    from PyQt6.QtGui import QColor
    from PyQt6.QtWidgets import QColorDialog
    color = QColorDialog.getColor(
        initial=QColor(wizard.wizard_accent_color),
        parent=wizard,
        title=tr("settings.theme_accent.color_dialog_title"),
    )
    if color.isValid():
        _apply_accent(wizard, color.name(), mode="custom")


def _reset_accent_color(wizard):
    from src.gui.theme import ThemeManager
    ThemeManager.set_accent_mode("system")
    detected = ThemeManager.accent() or DEFAULT_ACCENT
    _apply_accent(wizard, detected, mode="system")


def _apply_accent_button_style(wizard, hex_code: str, mode: str):
    if not hasattr(wizard, "wizard_accent_btn"):
        return
    btn = wizard.wizard_accent_btn
    if mode == "custom":
        btn.set_variant(ButtonVariant.PRIMARY)
        btn.set_accent(hex_code)
        btn.setText(hex_code)
    else:
        btn.set_variant(ButtonVariant.FILLED)
        btn.set_accent(None)
        btn.setText(tr("wizard.appearance.system_accent_btn"))


def _apply_accent(wizard, hex_code: str, mode: str = "custom"):
    wizard.wizard_accent_color = hex_code
    wizard.wizard_accent_mode = mode
    from src.gui.theme import ThemeManager

    if mode == "custom":
        Styles.set_accent_color(hex_code)
    else:
        ThemeManager.set_accent_mode("system")

    _apply_accent_button_style(wizard, hex_code, mode)
    wizard.refresh_accent()


def build_stockfish_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(50, 30, 50, 30)
    layout.setSpacing(10)

    heading = Label(tr("wizard.stockfish.title"), role=TextRole.SECTION_TITLE)
    layout.addWidget(heading)

    helper = Label(
        tr("wizard.stockfish.subtitle"),
        role=TextRole.BODY,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    layout.addWidget(helper)

    card = _wizard_card("stockfishCard", padding=18, spacing=12)
    card_layout = card.body_layout

    status_row = QHBoxLayout()
    status_row.setSpacing(10)
    wizard.sf_icon_label = IconLabel(size=24, tone=TextTone.MUTED, fallback="⚙")
    status_row.addWidget(wizard.sf_icon_label)

    status_text_col = QVBoxLayout()
    status_text_col.setSpacing(3)
    wizard.sf_status = Label(
        tr("wizard.stockfish.checking"),
        role=TextRole.BODY_LARGE,
        weight=700,
    )
    status_text_col.addWidget(wizard.sf_status)

    wizard.sf_detail = Label(
        "", role=TextRole.BODY, tone=TextTone.SECONDARY, wrap=True
    )
    status_text_col.addWidget(wizard.sf_detail)
    status_row.addLayout(status_text_col, 1)
    card_layout.addLayout(status_row)

    # Progress bar with stage description
    wizard.sf_progress_desc = Label("", role=TextRole.MICRO, tone=TextTone.MUTED)
    wizard.sf_progress_desc.setVisible(False)
    card_layout.addWidget(wizard.sf_progress_desc)

    wizard.sf_progress = ProgressBar()
    wizard.sf_progress.setVisible(False)
    card_layout.addWidget(wizard.sf_progress)

    # Action buttons row
    btn_row = QHBoxLayout()
    btn_row.setSpacing(10)

    wizard.sf_download_btn = Button(
        tr("wizard.stockfish.download_btn"),
        ButtonVariant.PRIMARY,
        on_click=wizard._download_stockfish,
    )
    _apply_min_height(wizard.sf_download_btn, 38)
    wizard.sf_download_btn.setVisible(False)
    btn_row.addWidget(wizard.sf_download_btn)

    wizard.sf_cancel_btn = Button(
        tr("action.cancel"),
        ButtonVariant.FILLED,
        on_click=wizard._cancel_stockfish_download,
    )
    _apply_min_height(wizard.sf_cancel_btn, 38)
    wizard.sf_cancel_btn.setVisible(False)
    btn_row.addWidget(wizard.sf_cancel_btn)

    wizard.sf_browse_btn = Button(
        tr("action.browse"),
        ButtonVariant.FILLED,
        on_click=lambda: _browse_stockfish_binary(wizard),
    )
    _apply_min_height(wizard.sf_browse_btn, 38)
    btn_row.addWidget(wizard.sf_browse_btn)

    btn_row.addStretch()
    card_layout.addLayout(btn_row)

    layout.addWidget(card)
    layout.addStretch()
    page._on_show = wizard._detect_stockfish
    return page


def _browse_stockfish_binary(wizard):
    file_path, _ = QFileDialog.getOpenFileName(
        wizard,
        tr("wizard.stockfish.browse_title"),
        "",
        tr("wizard.stockfish.browse_filter"),
    )
    if file_path:
        wizard._set_custom_stockfish_path(file_path)


def build_llm_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(50, 24, 50, 24)
    layout.setSpacing(8)

    heading = Label(tr("wizard.llm.title"), role=TextRole.SECTION_TITLE)
    layout.addWidget(heading)

    helper = Label(
        tr("wizard.llm.subtitle"),
        role=TextRole.BODY,
        tone=TextTone.SECONDARY,
        wrap=True,
    )
    layout.addWidget(helper)

    card = _wizard_card("llmCard", padding=(16, 14), spacing=8)
    card_layout = card.body_layout

    # Provider dropdown row
    prov_row = QHBoxLayout()
    lbl = Label(tr("wizard.llm.provider_label"), role=TextRole.BODY, weight=600)
    prov_row.addWidget(lbl)

    wizard.llm_provider_combo = Select()
    for prov_key, prov_info in PROVIDERS.items():
        label_fn = _PROVIDER_LABEL_FNS.get(prov_key)
        wizard.llm_provider_combo.addItem(
            label_fn() if label_fn else prov_info.get("label", prov_key.title()),
            prov_key,
        )
    wizard.llm_provider_combo.currentIndexChanged.connect(lambda: _on_provider_changed(wizard))
    prov_row.addWidget(wizard.llm_provider_combo, 1)

    wizard.llm_portal_link = LinkLabel()
    prov_row.addWidget(wizard.llm_portal_link)
    card_layout.addLayout(prov_row)

    # API Key row
    wizard.llm_key_label = Label(tr("settings.api.api_key_label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(wizard.llm_key_label)

    wizard.llm_key_input = Input(
        placeholder="gsk_...", size=InputSize.LG, password=True
    )
    card_layout.addWidget(wizard.llm_key_input)

    # Model input row
    wizard.llm_model_label = Label(tr("settings.api.model_label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(wizard.llm_model_label)

    wizard.llm_model_input = Input(
        placeholder="llama-3.3-70b-versatile", size=InputSize.LG
    )
    card_layout.addWidget(wizard.llm_model_input)

    # Base URL row (shown for custom / local)
    wizard.llm_base_url_label = Label(tr("settings.api.base_url_label"), role=TextRole.BODY, weight=600)
    card_layout.addWidget(wizard.llm_base_url_label)

    wizard.llm_base_url_input = Input(
        placeholder="https://api.openai.com/v1", size=InputSize.LG
    )
    card_layout.addWidget(wizard.llm_base_url_input)

    # Test button & result row
    test_row = QHBoxLayout()
    wizard.llm_test_btn = Button(
        tr("wizard.llm.test_btn"),
        ButtonVariant.FILLED,
        on_click=wizard._test_llm,
    )
    _apply_min_height(wizard.llm_test_btn, 36)
    test_row.addWidget(wizard.llm_test_btn)

    wizard.llm_test_result = Label(
        "", role=TextRole.CAPTION, tone=TextTone.SECONDARY, wrap=True
    )
    test_row.addWidget(wizard.llm_test_result, 1)
    card_layout.addLayout(test_row)

    layout.addWidget(card)
    layout.addStretch()

    page._on_show = lambda: _update_llm_ui_hints(wizard)
    return page


def _update_llm_ui_hints(wizard):
    idx = wizard.llm_provider_combo.currentIndex()
    prov_key = wizard.llm_provider_combo.itemData(idx) or "groq"
    prov_info = PROVIDERS.get(prov_key, PROVIDERS["custom"])

    key_ph_fn = _PROVIDER_KEY_PH_FNS.get(prov_key)
    key_ph = key_ph_fn() if key_ph_fn else prov_info.get("key_placeholder", "")
    model_ph_fn = _PROVIDER_MODEL_PH_FNS.get(prov_key)
    model_ph = (
        model_ph_fn() if model_ph_fn else prov_info.get("model_placeholder", "")
    )
    help_url = prov_info.get("help_url", "")

    wizard.llm_key_input.setPlaceholderText(key_ph)
    wizard.llm_model_input.setPlaceholderText(model_ph)

    # Show/hide base URL field for Custom and LM Studio
    is_custom = prov_key in ("custom", "lmstudio")
    wizard.llm_base_url_label.setVisible(is_custom)
    wizard.llm_base_url_input.setVisible(is_custom)

    if help_url:
        wizard.llm_portal_link.set_link(help_url, tr("wizard.llm.get_key_link"))
        wizard.llm_portal_link.setVisible(True)
    else:
        wizard.llm_portal_link.setVisible(False)


def _on_provider_changed(wizard):
    idx = wizard.llm_provider_combo.currentIndex()
    prov_key = wizard.llm_provider_combo.itemData(idx) or "groq"
    prov_info = PROVIDERS.get(prov_key, PROVIDERS["custom"])

    _update_llm_ui_hints(wizard)

    prev_prov = getattr(wizard, "_last_selected_provider", None)
    wizard._last_selected_provider = prov_key

    # Only replace field contents if provider was changed to a different one
    if prev_prov is not None and prev_prov != prov_key:
        wizard.llm_model_input.setText(prov_info.get("default_model", ""))
        wizard.llm_base_url_input.setText(prov_info.get("base_url", ""))
        wizard.llm_key_input.setText("")
        wizard.llm_test_result.setText("")
    elif not wizard.llm_model_input.text().strip():
        # First time setup / blank input: seed defaults
        wizard.llm_model_input.setText(prov_info.get("default_model", ""))
        if not wizard.llm_base_url_input.text().strip():
            wizard.llm_base_url_input.setText(prov_info.get("base_url", ""))


def build_done_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(50, 24, 50, 24)
    layout.setSpacing(0)

    layout.addStretch(1)

    # Success Icon
    wizard.done_icon_label = IconLabel(
        size=72,
        tone=TextTone.ACCENT,
        fallback="✓",
    )
    wizard.done_icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    wizard._update_done_icon()
    layout.addWidget(wizard.done_icon_label, alignment=Qt.AlignmentFlag.AlignCenter)

    layout.addSpacing(14)

    heading = Label(tr("wizard.done.title"), role=TextRole.PAGE_TITLE)
    heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(heading)

    layout.addSpacing(4)

    wizard.ready_label = Label(
        tr("wizard.done.subtitle"),
        role=TextRole.BODY,
        weight=600,
        tone=TextTone.ACCENT,
    )
    wizard.ready_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(wizard.ready_label)

    layout.addSpacing(16)

    # Summary card container
    summary_card = _wizard_card("summaryCard", padding=(18, 12), spacing=0)
    card_layout = summary_card.body_layout
    layout.addWidget(summary_card)

    wizard._done_card_layout = card_layout
    wizard._done_summary_card = summary_card

    layout.addSpacing(18)

    wizard.done_btn = Button(
        tr("wizard.done.launch_btn"),
        ButtonVariant.PRIMARY,
        size=ButtonSize.LG,
        on_click=wizard._on_finish,
    )
    _apply_min_height(wizard.done_btn, 44)
    layout.addWidget(wizard.done_btn, alignment=Qt.AlignmentFlag.AlignCenter)

    layout.addStretch(1)

    wizard.summary_label = Label("", role=TextRole.BODY)
    wizard.summary_label.setVisible(False)
    layout.addWidget(wizard.summary_label)

    def _on_done_show():
        """Rebuild the summary card rows with QtAwesome icons."""
        while wizard._done_card_layout.count():
            item = wizard._done_card_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        raw = wizard.summary_label.text()
        items = raw.split("\n") if raw else []
        valid_items = [x for x in items if x.strip()]

        for i, item in enumerate(valid_items):
            is_warning = item.startswith("⚠")
            is_check = item.startswith("✓")

            if is_warning:
                icon_name = "exclamation-triangle"
                text = item[1:].strip()
            elif is_check:
                icon_name = "check-circle"
                text = item[1:].strip()
            else:
                icon_name = "info-circle"
                text = item.strip()

            row = QWidget()
            Styles.apply_transparent(row, borderless=False)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 8, 0, 8)
            row_layout.setSpacing(12)

            if is_warning:
                tone = TextTone.MISTAKE
            elif is_check:
                tone = TextTone.BEST
            else:
                tone = TextTone.MUTED
            icon_lbl = IconLabel(
                icon_name if HAS_QTAWESOME else None,
                size=20,
                tone=tone,
                fallback="✓" if is_check else ("⚠" if is_warning else "•"),
            )
            row_layout.addWidget(icon_lbl)

            text_lbl = Label(text, role=TextRole.BODY, wrap=True)
            row_layout.addWidget(text_lbl, 1)

            wizard._done_card_layout.addWidget(row)

            if i < len(valid_items) - 1:
                divider = QWidget()
                divider.setFixedHeight(1)
                divider.setObjectName("ReportDivider")
                wizard._done_card_layout.addWidget(divider)

    wizard._on_done_show = _on_done_show
    page._on_show = _on_done_show
    return page
