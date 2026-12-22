import os

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.config.analysis_presets import DEFAULT_PRESET, PRESETS
from src.constants import (
    DEFAULT_ACCENT,
    DEFAULT_BOARD_THEME,
    DEFAULT_UI_TEXT_SCALE,
    PROVIDERS,
    UI_TEXT_SCALE_PRESETS,
)
from src.gui.components import (
    AccentSwatch,
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardGroup,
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
    ThemeCard,
)
from src.gui.icons import HAS_QTAWESOME
from src.gui.styles import Styles
from src.gui.theme import ACCENT_PRESETS, DARK, LIGHT, ThemeManager
from src.gui.utils.assets import app_logo_path
from src.gui.views.settings.analysis_preset_settings import AnalysisPresetCard
from src.gui.views.settings.board_preview import BoardThemePreview
from src.gui.views.settings.theme_gallery import (
    _BASE_THEME_IDS,
    _SYSTEM_THEME,
    _THEME_ORDER,
    _bundle_description,
    _bundle_display_name,
    _bundle_mode_label,
)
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

_TEXT_SCALE_LABEL_FNS = {
    "90": lambda: tr("settings.ui_text_scale.choice.90"),
    "100": lambda: tr("settings.ui_text_scale.choice.100"),
    "115": lambda: tr("settings.ui_text_scale.choice.115"),
    "125": lambda: tr("settings.ui_text_scale.choice.125"),
    "140": lambda: tr("settings.ui_text_scale.choice.140"),
    "155": lambda: tr("settings.ui_text_scale.choice.155"),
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
    btn_space.setFixedHeight(8)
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


def _theme_preview_colors(mode: str) -> list[str]:
    if mode == _SYSTEM_THEME:
        accent = ThemeManager.accent()
        light = LIGHT.with_accent(accent)
        dark = DARK.with_accent(accent)
        return [light.background, dark.background, light.surface, dark.surface, accent]
    palette = ThemeManager.preview_palette(mode)
    if palette is None:
        return []
    return [palette.background, palette.surface, palette.accent]


def _wizard_theme_label(mode: str) -> str:
    if mode == _SYSTEM_THEME:
        return tr("settings.theme_gallery.system_title")
    bundle = ThemeManager.registered_bundles().get(mode)
    if bundle is not None:
        return _bundle_display_name(bundle)
    return mode.replace("_", " ").title()


def build_appearance_page(wizard) -> QWidget:
    page = QWidget()
    page.setObjectName("wizardPage")
    layout = QVBoxLayout(page)
    layout.setContentsMargins(44, 22, 44, 20)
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

    # Compact visual theme picker (System + Base + Built-in bundles)
    theme_card = _wizard_card("appearanceCard", padding=(14, 12), spacing=10)
    theme_layout = theme_card.body_layout

    mode_lbl = Label(tr("wizard.appearance.app_theme"), role=TextRole.BODY, weight=600)
    theme_layout.addWidget(mode_lbl)

    wizard.wizard_theme_group = CardGroup(mode="single", parent=theme_card)
    wizard.wizard_theme_cards: dict[str, ThemeCard] = {}

    bundles = ThemeManager.registered_bundles()
    entries: list[tuple[str, str, str, str]] = [
        (
            _SYSTEM_THEME,
            tr("settings.theme_gallery.system_title"),
            tr("settings.theme_gallery.system_badge"),
            tr("settings.theme_gallery.system_description"),
        ),
    ]
    for bundle_id in _BASE_THEME_IDS:
        bundle = bundles.get(bundle_id)
        if bundle is not None:
            entries.append(
                (
                    bundle.id,
                    _bundle_display_name(bundle),
                    _bundle_mode_label(bundle),
                    _bundle_description(bundle),
                )
            )
    for bundle_id in _THEME_ORDER:
        bundle = bundles.get(bundle_id)
        if bundle is not None:
            entries.append(
                (
                    bundle.id,
                    _bundle_display_name(bundle),
                    _bundle_mode_label(bundle),
                    _bundle_description(bundle),
                )
            )

    grid = QGridLayout()
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(10)
    grid.setVerticalSpacing(8)
    columns = 3
    for idx, (value, title, mode_label, description) in enumerate(entries):
        card = ThemeCard(
            value,
            title,
            mode_label,
            description,
            _theme_preview_colors(value),
            theme_card,
        )
        card.setMinimumWidth(210)
        wizard.wizard_theme_cards[value] = card
        wizard.wizard_theme_group.add_card(card, value)
        grid.addWidget(card, idx // columns, idx % columns)
    theme_layout.addLayout(grid)

    wizard.wizard_theme_group.card_clicked.connect(
        lambda theme_id: _on_theme_mode_changed(wizard, theme_id)
    )
    layout.addWidget(theme_card)

    # Bottom row: Live Board Preview + Board/Text Scale/Accent controls
    details_card = _wizard_card("appearanceDetailsCard", padding=(14, 12), spacing=10)
    details_row = QHBoxLayout()
    details_row.setContentsMargins(0, 0, 0, 0)
    details_row.setSpacing(16)

    wizard.wizard_board_preview = BoardThemePreview(details_card)
    wizard.wizard_board_preview.setFixedSize(112, 112)
    details_row.addWidget(wizard.wizard_board_preview, 0, Qt.AlignmentFlag.AlignVCenter)

    controls_col = QVBoxLayout()
    controls_col.setContentsMargins(0, 0, 0, 0)
    controls_col.setSpacing(8)

    top_selects = QHBoxLayout()
    top_selects.setSpacing(12)

    board_col = QVBoxLayout()
    board_col.setSpacing(4)
    board_col.addWidget(Label(tr("settings.board_theme.label"), role=TextRole.BODY, weight=600))
    wizard.wizard_theme_combo = Select()
    wizard.wizard_theme_combo.addItems(list(Styles.BOARD_THEMES.keys()))
    wizard.wizard_theme_combo.setCurrentText(DEFAULT_BOARD_THEME)
    wizard.wizard_theme_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    wizard.wizard_theme_combo.currentTextChanged.connect(
        lambda name: _update_board_preview(wizard, name)
    )
    board_col.addWidget(wizard.wizard_theme_combo)
    top_selects.addLayout(board_col, 1)

    scale_col = QVBoxLayout()
    scale_col.setSpacing(4)
    scale_col.addWidget(Label(tr("settings.ui_text_scale.label"), role=TextRole.BODY, weight=600))
    wizard.wizard_text_scale_combo = Select()
    for pct in UI_TEXT_SCALE_PRESETS:
        label_fn = _TEXT_SCALE_LABEL_FNS.get(pct)
        wizard.wizard_text_scale_combo.addItem(
            label_fn() if label_fn else f"{pct}%", pct
        )
    wizard.wizard_text_scale_combo.setCurrentIndex(
        max(0, UI_TEXT_SCALE_PRESETS.index(DEFAULT_UI_TEXT_SCALE))
    )
    wizard.wizard_text_scale_combo.currentIndexChanged.connect(
        lambda: _on_text_scale_changed(wizard)
    )
    scale_col.addWidget(wizard.wizard_text_scale_combo)
    top_selects.addLayout(scale_col, 1)
    controls_col.addLayout(top_selects)

    controls_col.addWidget(Label(tr("wizard.appearance.accent_color"), role=TextRole.BODY, weight=600))
    accent_row = QHBoxLayout()
    accent_row.setContentsMargins(0, 2, 0, 0)
    accent_row.setSpacing(10)
    wizard.wizard_accent_group = QButtonGroup(details_card)
    wizard.wizard_accent_group.setExclusive(True)
    wizard.wizard_accent_swatches: dict[str, AccentSwatch] = {}
    runtime_mode = ThemeManager.mode()
    for preset in ACCENT_PRESETS:
        swatch = AccentSwatch(preset.color(runtime_mode), preset.name, details_card)
        wizard.wizard_accent_group.addButton(swatch)
        swatch.clicked.connect(
            lambda _checked=False, choice=preset: _apply_accent(
                wizard, choice.color(ThemeManager.mode()), mode="custom"
            )
        )
        accent_row.addWidget(swatch)
        wizard.wizard_accent_swatches[preset.name] = swatch

    wizard.wizard_reset_accent_btn = Button(
        tr("settings.theme_accent.system_accent_btn"),
        ButtonVariant.GHOST,
        ButtonSize.SM,
        checkable=True,
        tooltip=tr("settings.theme_accent.system_accent_tooltip"),
        on_click=lambda: _reset_accent_color(wizard),
        parent=details_card,
    )
    accent_row.addSpacing(8)
    accent_row.addWidget(wizard.wizard_reset_accent_btn)
    accent_row.addStretch(1)
    controls_col.addLayout(accent_row)

    details_row.addLayout(controls_col, 1)
    details_card.body_layout.addLayout(details_row)
    layout.addWidget(details_card)

    wizard.wizard_accent_color = DEFAULT_ACCENT
    wizard.wizard_accent_mode = "system"
    wizard.wizard_theme_mode = _SYSTEM_THEME
    wizard.wizard_theme_group.set_selected_ids([_SYSTEM_THEME], emit=False)
    _apply_accent_button_style(wizard, wizard.wizard_accent_color, wizard.wizard_accent_mode)
    _update_board_preview(wizard, DEFAULT_BOARD_THEME)
    layout.addStretch()
    return page


def _update_board_preview(wizard, board_theme: str) -> None:
    if not hasattr(wizard, "wizard_board_preview"):
        return
    cfg = wizard.config_manager
    wizard.wizard_board_preview.set_themes(
        board_theme,
        getattr(cfg, "piece_theme", "Standard"),
        getattr(cfg, "board_texture", None),
        getattr(cfg, "board_texture_strength", None),
    )


def _on_text_scale_changed(wizard) -> None:
    if getattr(wizard, "_populating", False):
        return
    pct = wizard.wizard_text_scale_combo.currentData() or DEFAULT_UI_TEXT_SCALE
    wizard.settings["ui_text_scale"] = str(pct)
    ThemeManager.set_text_scale(int(pct) / 100.0)


def _on_theme_mode_changed(wizard, mode: str) -> None:
    selected = mode or _SYSTEM_THEME
    wizard.wizard_theme_mode = selected
    wizard.settings["theme_mode"] = selected
    ThemeManager.set_theme_mode(selected)
    wizard.refresh_accent()


def _refresh_wizard_theme_swatches(wizard) -> None:
    cards = getattr(wizard, "wizard_theme_cards", {})
    for value, card in cards.items():
        card.set_swatches(_theme_preview_colors(value))
    swatches = getattr(wizard, "wizard_accent_swatches", {})
    mode = ThemeManager.mode()
    for preset in ACCENT_PRESETS:
        swatch = swatches.get(preset.name)
        if swatch is not None:
            swatch.set_color(preset.color(mode))


def _reset_accent_color(wizard):
    ThemeManager.set_accent_mode("system")
    detected = ThemeManager.accent() or DEFAULT_ACCENT
    _apply_accent(wizard, detected, mode="system")


def _apply_accent_button_style(wizard, hex_code: str, mode: str):
    swatches = getattr(wizard, "wizard_accent_swatches", {})
    reset_btn = getattr(wizard, "wizard_reset_accent_btn", None)
    if reset_btn is not None:
        reset_btn.setChecked(mode != "custom")
    normalized = (hex_code or "").lower()
    runtime_mode = ThemeManager.mode()
    for preset in ACCENT_PRESETS:
        swatch = swatches.get(preset.name)
        if swatch is not None:
            swatch.setChecked(
                mode == "custom" and preset.color(runtime_mode).lower() == normalized
            )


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

    # Performance preset picker (defaults to Light for thermal-safe laptop runs)
    preset_card = _wizard_card("stockfishPresetCard", padding=(16, 14), spacing=10)
    preset_layout = preset_card.body_layout
    preset_layout.addWidget(
        Label(tr("wizard.stockfish.preset_label"), role=TextRole.BODY, weight=600)
    )

    wizard.wizard_preset_group = CardGroup(mode="single", parent=preset_card)
    wizard.wizard_preset_cards: dict[str, AnalysisPresetCard] = {}
    preset_row = QHBoxLayout()
    preset_row.setContentsMargins(0, 0, 0, 0)
    preset_row.setSpacing(10)
    for preset in PRESETS:
        pcard = AnalysisPresetCard(preset, preset_card)
        pcard.set_group(wizard.wizard_preset_group)
        wizard.wizard_preset_cards[preset.key] = pcard
        wizard.wizard_preset_group.add_card(pcard, preset.key)
        preset_row.addWidget(pcard, 1)
    preset_layout.addLayout(preset_row)
    preset_layout.addWidget(
        Label(
            tr("wizard.stockfish.preset_hint"),
            role=TextRole.MICRO,
            tone=TextTone.MUTED,
            wrap=True,
        )
    )
    wizard.wizard_preset_group.card_clicked.connect(
        lambda key: wizard.settings.__setitem__("analysis_preset", key)
    )
    wizard.wizard_preset_group.set_selected_ids([DEFAULT_PRESET], emit=False)
    wizard.settings["analysis_preset"] = DEFAULT_PRESET
    layout.addWidget(preset_card)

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
