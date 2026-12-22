import os
import subprocess
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QStackedWidget,
    QVBoxLayout,
)

from src.backend.analysis.engine import invalidate_engine_cache, resolve_engine_path
from src.backend.engine.downloader import probe_engine_binary
from src.config.analysis_presets import (
    DEFAULT_PRESET,
    MANAGED_KEYS,
    PRESET_BY_KEY,
    infer_preset,
)
from src.constants import DEFAULT_ACCENT, DEFAULT_UI_TEXT_SCALE, PROVIDERS
from src.gui.components import TextTone
from src.gui.dialogs.wizard.wizard_nav_bar import WizardNavBar
from src.gui.dialogs.wizard.wizard_pages import (
    _apply_accent,
    _apply_accent_button_style,
    _refresh_wizard_theme_swatches,
    _update_board_preview,
    _update_llm_ui_hints,
    _wizard_theme_label,
    build_appearance_page,
    build_done_page,
    build_gatekeeper_page,
    build_llm_page,
    build_profile_page,
    build_stockfish_page,
    build_welcome_page,
)
from src.gui.icons import HAS_QTAWESOME
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.i18n import tr
from src.utils.logger import logger
from src.utils.path_utils import get_engine_data_dir
from src.workers import LLMTestWorker, StockfishDownloadWorker


class SetupWizard(QDialog):
    WIZARD_WIDTH = 820
    WIZARD_HEIGHT = 680

    def __init__(self, config_manager, parent=None):
        super().__init__(parent)
        self.config_manager = config_manager
        self.settings = {}
        self.current_page = 0
        self._llm_worker = None
        self._download_worker = None
        self._populating = False
        self._original_appearance = (
            config_manager.theme_mode,
            config_manager.accent_mode,
            config_manager.accent_color,
            config_manager.get("ui_text_scale", DEFAULT_UI_TEXT_SCALE),
        )

        self.setWindowTitle(tr("wizard.window_title"))
        self.setMinimumSize(self.WIZARD_WIDTH, self.WIZARD_HEIGHT)
        self.resize(self.WIZARD_WIDTH, self.WIZARD_HEIGHT)

        self._build_ui()
        self._populate_from_config()

        # Gatekeeper skip check for non-macOS or non-frozen runs
        is_macos_frozen = getattr(sys, "frozen", False) and sys.platform == "darwin"
        initial_page = 0 if is_macos_frozen else 1
        self._show_page(initial_page)

    def _build_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.stack = QStackedWidget()
        self.stack.setObjectName("wizardStack")
        self.stack.addWidget(build_gatekeeper_page(self))   # 0
        self.stack.addWidget(build_welcome_page(self))      # 1
        self.stack.addWidget(build_profile_page(self))      # 2
        self.stack.addWidget(build_appearance_page(self))   # 3
        self.stack.addWidget(build_stockfish_page(self))    # 4
        self.stack.addWidget(build_llm_page(self))          # 5
        self.stack.addWidget(build_done_page(self))         # 6
        layout.addWidget(self.stack, 1)

        self.nav_bar = WizardNavBar()
        self.nav_bar.next_btn.clicked.connect(self._on_next)
        self.nav_bar.back_btn.clicked.connect(self._on_back)
        self.nav_bar.skip_btn.clicked.connect(self._on_skip)
        layout.addWidget(self.nav_bar)

    def refresh_accent(self):
        self.nav_bar.refresh_theme()
        self.nav_bar.update(self.current_page)

        accent_col = getattr(self, "wizard_accent_color", DEFAULT_ACCENT)
        accent_mode = getattr(self, "wizard_accent_mode", "system")
        _apply_accent_button_style(self, accent_col, accent_mode)

        _refresh_wizard_theme_swatches(self)

        if hasattr(self, "sf_icon_label") and (self._download_worker is None or not self._download_worker.isRunning()):
            self._detect_stockfish()

        self._update_done_icon()
        self._update_lichess_tok_link()

        if hasattr(self, "llm_provider_combo"):
            _update_llm_ui_hints(self)

        if self.current_page == 6 and hasattr(self, "_on_done_show"):
            self._on_done_show()

    def _update_lichess_tok_link(self):
        if hasattr(self, "lichess_tok_link"):
            self.lichess_tok_link.set_link(
                "https://lichess.org/account/oauth/token",
                tr("wizard.profile.create_token_link"),
            )

    def _update_done_icon(self):
        if not hasattr(self, 'done_icon_label'):
            return
        self.done_icon_label.set_icon(
            "check-circle" if HAS_QTAWESOME else None
        )

    def _show_page(self, index):
        self.current_page = index
        self.stack.setCurrentIndex(index)
        self.nav_bar.update(index)

        if index == 0:
            QTimer.singleShot(150, self._run_gatekeeper)
        elif index == 6:
            parts = []
            theme_mode = self.settings.get("theme_mode") or self.config_manager.theme_mode
            scale_pct = self.settings.get("ui_text_scale") or self.config_manager.get(
                "ui_text_scale", DEFAULT_UI_TEXT_SCALE
            )
            parts.append(
                tr(
                    "wizard.done.theme",
                    theme=_wizard_theme_label(theme_mode),
                    scale=scale_pct,
                )
            )

            engine = self.settings.get("engine_path") or self.config_manager.engine_path
            preset_key = self.settings.get("analysis_preset", DEFAULT_PRESET)
            preset_obj = PRESET_BY_KEY.get(preset_key)
            if engine and engine != "stockfish":
                if preset_obj is not None:
                    parts.append(
                        tr(
                            "wizard.done.engine_ready_preset",
                            name=Path(engine).name,
                            preset=preset_obj.title,
                        )
                    )
                else:
                    parts.append(
                        tr("wizard.done.engine_ready", name=Path(engine).name)
                    )
            else:
                parts.append(tr("wizard.done.engine_missing"))

            llm_info = self.settings.get("llm_profile")
            if llm_info and (llm_info.get("api_key") or not llm_info.get("requires_key", True)):
                prov = llm_info.get("provider", "Groq").title()
                parts.append(tr("wizard.done.coach_configured", provider=prov))
            else:
                parts.append(tr("wizard.done.coach_skipped"))

            cc = self.settings.get("chesscom_username") or self.config_manager.chesscom_username
            li = self.settings.get("lichess_username") or self.config_manager.lichess_username
            accounts = []
            if cc:
                accounts.append(tr("wizard.done.platform.chesscom"))
            if li:
                accounts.append(tr("wizard.done.platform.lichess"))
            if accounts:
                parts.append(
                    tr("wizard.done.accounts_linked", accounts=", ".join(accounts))
                )
            else:
                parts.append(tr("wizard.done.accounts_skipped"))

            self.summary_label.setText("\n".join(parts))

        page = self.stack.currentWidget()
        on_show = getattr(page, "_on_show", None)
        if on_show:
            on_show()

    def _go_to(self, index):
        self._show_page(index)

    def _on_next(self):
        self._save_current_page()
        if self.current_page == 6:
            self._persist_settings()
            self.accept()
        else:
            self._show_page(self.current_page + 1)

    def _on_back(self):
        # Save current page inputs before navigating back
        if self.current_page > 1:
            self._save_current_page()
            self._show_page(self.current_page - 1)

    def _on_skip(self):
        self._show_page(6)

    def _on_finish(self):
        self._save_current_page()
        self._persist_settings()
        self.accept()

    def _save_current_page(self):
        idx = self.current_page
        if idx == 2:
            self.settings["chesscom_username"] = self.chesscom_input.text().strip()
            self.settings["lichess_username"] = self.lichess_input.text().strip()
            self.settings["lichess_token"] = self.lichess_token_input.text().strip()
        elif idx == 3:
            if hasattr(self, "wizard_theme_combo"):
                self.settings["board_theme"] = self.wizard_theme_combo.currentText()
            if hasattr(self, "wizard_theme_mode"):
                self.settings["theme_mode"] = self.wizard_theme_mode
            if hasattr(self, "wizard_text_scale_combo"):
                self.settings["ui_text_scale"] = str(
                    self.wizard_text_scale_combo.currentData() or DEFAULT_UI_TEXT_SCALE
                )
            self.settings["accent_color"] = getattr(self, "wizard_accent_color", DEFAULT_ACCENT)
            self.settings["accent_mode"] = getattr(self, "wizard_accent_mode", "system")
        elif idx == 4 and hasattr(self, "wizard_preset_group"):
            selected_ids = self.wizard_preset_group.selected_ids()
            if selected_ids:
                self.settings["analysis_preset"] = selected_ids[0]
        elif idx == 5:
            prov_idx = self.llm_provider_combo.currentIndex()
            prov_key = self.llm_provider_combo.itemData(prov_idx) or "groq"
            prov_preset = PROVIDERS.get(prov_key, PROVIDERS["custom"])

            key = self.llm_key_input.text().strip()
            model = self.llm_model_input.text().strip() or prov_preset.get("default_model", "")
            base_url = self.llm_base_url_input.text().strip() or prov_preset.get("base_url", "")

            if key or model or not prov_preset.get("requires_key", True):
                self.settings["llm_profile"] = {
                    "provider": prov_key,
                    "api_key": key,
                    "model": model,
                    "base_url": base_url,
                    "requires_key": prov_preset.get("requires_key", True)
                }

    def _populate_from_config(self):
        self._populating = True
        try:
            self.chesscom_input.setText(self.config_manager.chesscom_username)
            self.lichess_input.setText(self.config_manager.lichess_username)
            self.lichess_token_input.setText(self.config_manager.lichess_token)

            # Pre-populate appearance preferences
            saved_board_theme = self.config_manager.board_theme
            if hasattr(self, "wizard_theme_combo"):
                self.wizard_theme_combo.setCurrentText(saved_board_theme)
                _update_board_preview(self, saved_board_theme)

            saved_theme_mode = self.config_manager.theme_mode
            self.wizard_theme_mode = saved_theme_mode
            if hasattr(self, "wizard_theme_group"):
                target_mode = (
                    saved_theme_mode
                    if saved_theme_mode in self.wizard_theme_cards
                    else "system"
                )
                self.wizard_theme_group.set_selected_ids([target_mode], emit=False)

            saved_scale = str(
                self.config_manager.get("ui_text_scale", DEFAULT_UI_TEXT_SCALE)
            )
            if hasattr(self, "wizard_text_scale_combo"):
                for i in range(self.wizard_text_scale_combo.count()):
                    if self.wizard_text_scale_combo.itemData(i) == saved_scale:
                        self.wizard_text_scale_combo.setCurrentIndex(i)
                        break

            saved_preset = infer_preset(
                {key: self.config_manager.get(key) for key in MANAGED_KEYS}
            )
            if saved_preset not in PRESET_BY_KEY:
                saved_preset = DEFAULT_PRESET
            if hasattr(self, "wizard_preset_group"):
                self.wizard_preset_group.set_selected_ids([saved_preset], emit=False)
            self.settings["analysis_preset"] = saved_preset

            saved_accent = self.config_manager.accent_color
            saved_accent_mode = self.config_manager.accent_mode
            if saved_accent_mode == "custom" and saved_accent:
                _apply_accent(self, saved_accent, mode="custom")
            else:
                _apply_accent(self, DEFAULT_ACCENT, mode="system")
        finally:
            self._populating = False

        # Pre-populate active LLM profile if configured
        active_prof = self.config_manager.get_active_profile()
        if not active_prof:
            profiles = self.config_manager.llm_profiles
            if profiles:
                active_prof = profiles[0]

        if active_prof:
            prov = active_prof.get("provider", "groq")
            for i in range(self.llm_provider_combo.count()):
                if self.llm_provider_combo.itemData(i) == prov:
                    self.llm_provider_combo.setCurrentIndex(i)
                    break
            if active_prof.get("api_key"):
                self.llm_key_input.setText(active_prof.get("api_key", ""))
            if active_prof.get("model"):
                self.llm_model_input.setText(active_prof.get("model", ""))
            if active_prof.get("base_url"):
                self.llm_base_url_input.setText(active_prof.get("base_url", ""))
            self._last_selected_provider = prov
            self.settings["llm_profile"] = dict(active_prof)

    def _run_gatekeeper(self):
        if getattr(sys, "frozen", False) and sys.platform == "darwin":
            self.gatekeeper_label.setText(tr("wizard.gatekeeper.checking"))
            self.gatekeeper_detail.setText(tr("wizard.gatekeeper.checking_detail"))

            app_bundle = os.path.dirname(sys.executable)
            while not app_bundle.endswith(".app") and app_bundle != "/":
                app_bundle = os.path.dirname(app_bundle)

            if app_bundle.endswith(".app"):
                result = subprocess.run(
                    ["xattr", "-p", "com.apple.quarantine", app_bundle],
                    capture_output=True, text=True, timeout=5,
                )
                if result.returncode == 0 and result.stdout.strip():
                    subprocess.run(
                        ["xattr", "-dr", "com.apple.quarantine", app_bundle],
                        stderr=subprocess.DEVNULL, timeout=5,
                    )
                    self.gatekeeper_label.setText(tr("wizard.gatekeeper.permissions_ready"))
                    self.gatekeeper_detail.setText(tr("wizard.gatekeeper.configured_detail"))
                    logger.info("Gatekeeper: removed quarantine from .app bundle")
                else:
                    self.gatekeeper_label.setText(tr("wizard.gatekeeper.passed"))
                    self.gatekeeper_detail.setText(tr("wizard.gatekeeper.ready_detail"))
            else:
                self.gatekeeper_label.setText(tr("wizard.gatekeeper.passed"))
                self.gatekeeper_detail.setText(tr("wizard.gatekeeper.outside_container"))
        else:
            self.gatekeeper_label.setText(tr("wizard.gatekeeper.ready"))
            self.gatekeeper_detail.setText(tr("wizard.gatekeeper.starting_setup"))

        QTimer.singleShot(600, lambda: self._show_page(1))

    def _detect_stockfish(self):
        if self._download_worker is not None and self._download_worker.isRunning():
            return

        path = resolve_engine_path(self.config_manager)
        if path:
            self.sf_status.setText(tr("wizard.stockfish.ready"))
            self.sf_status.set_tone(TextTone.BEST)
            self.sf_detail.setText(tr("wizard.stockfish.found_binary", path=path))
            self.sf_detail.setVisible(True)
            self.sf_download_btn.setVisible(False)
            self.sf_cancel_btn.setVisible(False)
            self.sf_progress.setVisible(False)
            self.sf_progress_desc.setVisible(False)
            self.settings["engine_path"] = path
            if HAS_QTAWESOME:
                self.sf_icon_label.set_tone(TextTone.BEST)
                self.sf_icon_label.set_icon("check-circle")
        else:
            self.sf_status.setText(tr("wizard.stockfish.not_detected"))
            self.sf_status.set_tone(TextTone.MISTAKE)
            self.sf_detail.setText(tr("wizard.stockfish.not_detected_detail"))
            self.sf_detail.setVisible(True)
            self.sf_download_btn.setText(tr("wizard.stockfish.download_btn"))
            self.sf_download_btn.setVisible(True)
            self.sf_cancel_btn.setVisible(False)
            self.sf_progress.setVisible(False)
            self.sf_progress_desc.setVisible(False)
            if HAS_QTAWESOME:
                self.sf_icon_label.set_tone(TextTone.MISTAKE)
                self.sf_icon_label.set_icon("exclamation-circle")

    def _set_custom_stockfish_path(self, path: str):
        if not path or not os.path.exists(path):
            return

        if not probe_engine_binary(path):
            self.sf_status.setText(tr("wizard.stockfish.invalid"))
            self.sf_status.set_tone(TextTone.BLUNDER)
            self.sf_detail.setText(tr("wizard.stockfish.invalid_detail"))
            return

        invalidate_engine_cache()
        self.settings["engine_path"] = path
        self.sf_status.setText(tr("wizard.stockfish.ready_custom"))
        self.sf_status.set_tone(TextTone.BEST)
        self.sf_detail.setText(tr("wizard.stockfish.found_binary", path=path))
        self.sf_detail.setVisible(True)
        self.sf_download_btn.setVisible(False)
        self.sf_cancel_btn.setVisible(False)
        self.sf_progress.setVisible(False)
        self.sf_progress_desc.setVisible(False)
        if HAS_QTAWESOME:
            self.sf_icon_label.set_tone(TextTone.BEST)
            self.sf_icon_label.set_icon("check-circle")

    def _download_stockfish(self):
        self.sf_download_btn.setVisible(False)
        self.sf_cancel_btn.setVisible(True)
        self.sf_progress.setVisible(True)
        self.sf_progress.setValue(0)
        self.sf_progress_desc.setVisible(True)
        self.sf_progress_desc.setText(tr("wizard.stockfish.download_init"))
        self.sf_status.setText(tr("wizard.stockfish.downloading"))
        self.sf_status.set_tone(TextTone.PRIMARY)

        dest_dir = get_engine_data_dir()
        self._download_worker = StockfishDownloadWorker(dest_dir, self)
        self._download_worker.progress.connect(self._on_download_progress)
        self._download_worker.stage.connect(self._on_download_stage)
        self._download_worker.finished.connect(self._on_download_finished)
        self._download_worker.error.connect(self._on_download_error)
        self._download_worker.start()

    def _cancel_stockfish_download(self):
        if self._download_worker and self._download_worker.isRunning():
            self._download_worker.cancel()
            self._download_worker.wait(1500)
            self._download_worker = None

        self.sf_status.setText(tr("wizard.stockfish.download_cancelled"))
        self.sf_status.set_tone(TextTone.MISTAKE)
        self.sf_progress.setVisible(False)
        self.sf_progress_desc.setVisible(False)
        self.sf_download_btn.setText(tr("wizard.stockfish.download_btn"))
        self.sf_download_btn.setVisible(True)
        self.sf_cancel_btn.setVisible(False)

    def _on_download_progress(self, pct):
        self.sf_progress.setValue(pct)

    def _on_download_stage(self, stage_text):
        self.sf_progress_desc.setText(stage_text)

    def _on_download_finished(self, binary_path):
        self.sf_progress.setValue(100)
        invalidate_engine_cache()
        self.sf_status.setText(tr("wizard.stockfish.installed_status"))
        self.sf_status.set_tone(TextTone.BEST)
        self.settings["engine_path"] = binary_path
        self.sf_detail.setText(tr("wizard.stockfish.installed_detail", path=binary_path))
        self.sf_detail.setVisible(True)
        self.sf_download_btn.setVisible(False)
        self.sf_cancel_btn.setVisible(False)
        self.sf_progress.setVisible(False)
        self.sf_progress_desc.setVisible(False)
        if HAS_QTAWESOME:
            self.sf_icon_label.set_tone(TextTone.BEST)
            self.sf_icon_label.set_icon("check-circle")
        logger.info("SetupWizard: Stockfish downloaded to %s", binary_path)

    def _on_download_error(self, err_msg):
        logger.error("SetupWizard: Stockfish download failed: %s", err_msg)
        self.sf_status.setText(tr("wizard.stockfish.download_failed"))
        self.sf_status.set_tone(TextTone.BLUNDER)
        self.sf_detail.setText(tr("wizard.stockfish.error_detail", error=err_msg))
        self.sf_progress.setVisible(False)
        self.sf_progress_desc.setVisible(False)
        self.sf_download_btn.setText(tr("wizard.stockfish.retry_download_btn"))
        self.sf_download_btn.setVisible(True)
        self.sf_cancel_btn.setVisible(False)

    def _test_llm(self):
        prov_idx = self.llm_provider_combo.currentIndex()
        prov_key = self.llm_provider_combo.itemData(prov_idx) or "groq"
        prov_preset = PROVIDERS.get(prov_key, PROVIDERS["custom"])

        key = self.llm_key_input.text().strip()
        model = self.llm_model_input.text().strip() or prov_preset.get("default_model", "")
        base_url = self.llm_base_url_input.text().strip() or prov_preset.get("base_url", "")

        if prov_preset.get("requires_key", True) and not key:
            self.llm_test_result.setText(tr("wizard.llm.key_missing"))
            self.llm_test_result.set_tone(TextTone.MISTAKE)
            return

        if not base_url:
            self.llm_test_result.setText(tr("wizard.llm.base_url_missing"))
            self.llm_test_result.set_tone(TextTone.MISTAKE)
            return

        if not model:
            self.llm_test_result.setText(tr("wizard.llm.model_missing"))
            self.llm_test_result.set_tone(TextTone.MISTAKE)
            return

        self.llm_test_btn.setEnabled(False)
        self.llm_test_btn.setText(tr("wizard.llm.testing_btn"))
        self.llm_test_result.setText(tr("wizard.llm.connecting"))
        self.llm_test_result.set_tone(TextTone.MUTED)

        self._llm_worker = LLMTestWorker(key, base_url, model, self)
        self._llm_worker.finished.connect(self._on_llm_test_finished)
        self._llm_worker.start()

    def _on_llm_test_finished(self, success: bool, message: str):
        self.llm_test_btn.setEnabled(True)
        self.llm_test_btn.setText(tr("wizard.llm.test_btn"))

        if success:
            self.llm_test_result.setText(tr("wizard.llm.test_ok", message=message))
            self.llm_test_result.set_tone(TextTone.BEST)
        else:
            self.llm_test_result.setText(tr("wizard.llm.test_failed", message=message))
            self.llm_test_result.set_tone(TextTone.BLUNDER)

    def reject(self):
        """Restore live-previewed theme settings if the wizard is cancelled."""
        orig_theme, orig_accent_mode, orig_accent_color, orig_scale = (
            self._original_appearance
        )
        ThemeManager.set_theme_mode(orig_theme)
        if orig_accent_mode == "custom" and orig_accent_color:
            Styles.set_accent_color(orig_accent_color)
        else:
            ThemeManager.set_accent_mode("system")
        ThemeManager.set_text_scale(int(str(orig_scale)) / 100.0)
        super().reject()

    def _persist_settings(self):
        cfg = self.config_manager

        if "chesscom_username" in self.settings:
            cfg.set("chesscom_username", self.settings["chesscom_username"])
        if "lichess_username" in self.settings:
            cfg.set("lichess_username", self.settings["lichess_username"])
        if "lichess_token" in self.settings:
            cfg.set("lichess_token", self.settings["lichess_token"])
        if "engine_path" in self.settings:
            cfg.set("engine_path", self.settings["engine_path"])
        if "analysis_preset" in self.settings:
            preset = PRESET_BY_KEY.get(self.settings["analysis_preset"])
            if preset is not None:
                for key, value in preset.values().items():
                    cfg.set(key, value)
        if "ui_text_scale" in self.settings:
            scale_pct = str(self.settings["ui_text_scale"])
            cfg.set("ui_text_scale", scale_pct)
            ThemeManager.set_text_scale(int(scale_pct) / 100.0)

        if "llm_profile" in self.settings:
            prof = self.settings["llm_profile"]
            profiles = cfg.llm_profiles
            # Update existing matching provider or append new profile
            existing = next((p for p in profiles if p.get("provider", "").lower() == prof["provider"].lower()), None)
            if existing:
                existing["api_key"] = prof["api_key"]
                existing["model"] = prof["model"]
                existing["base_url"] = prof["base_url"]
            else:
                profiles.append({
                    "provider": prof["provider"],
                    "api_key": prof["api_key"],
                    "model": prof["model"],
                    "base_url": prof["base_url"],
                })
            cfg.set("llm_profiles", profiles)
            cfg.set("active_llm_provider", prof["provider"])

        if "board_theme" in self.settings:
            cfg.set("board_theme", self.settings["board_theme"])

        if "theme_mode" in self.settings:
            cfg.set("theme_mode", self.settings["theme_mode"])
            ThemeManager.set_theme_mode(self.settings["theme_mode"])

        accent_mode = self.settings.get("accent_mode", getattr(self, "wizard_accent_mode", "system"))
        cfg.set("accent_mode", accent_mode)
        if accent_mode == "custom":
            accent_col = self.settings.get("accent_color", getattr(self, "wizard_accent_color", DEFAULT_ACCENT))
            cfg.set("accent_color", accent_col)
            Styles.set_accent_color(accent_col)
        else:
            ThemeManager.set_accent_mode("system")
        cfg.set("setup_completed", True)

    def accepted_data(self) -> dict:
        return dict(self.settings)
