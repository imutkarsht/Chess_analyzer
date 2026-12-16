import multiprocessing
import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QEventLoop, QObject, QTimer, QtMsgType, pyqtSignal, qInstallMessageHandler
from PyQt6.QtWidgets import QApplication, QDialog

from src.backend.analysis.engine import resolve_engine_path
from src.constants import APP_LOGO_PATH
from src.utils.logger import logger
from src.utils.path_utils import get_resource_path, get_user_data_dir

# Persist matplotlib's font cache across frozen launches instead of letting
# PyInstaller's runtime hook point it at a fresh temp directory every run.
os.environ["MPLCONFIGDIR"] = os.path.join(get_user_data_dir(), "matplotlib")


def qt_message_handler(mode, context, message):
    # Suppress noisy Qt font/shaping logs already handled by fallback rendering
    if (
        "QFont::setPointSize: Point size <= 0" in message
        or "OpenType support missing for " in message
    ):
        return

    # Default behavior for other messages
    if mode == QtMsgType.QtInfoMsg:
        logger.info(f"Qt: {message}")
    elif mode == QtMsgType.QtWarningMsg:
        logger.warning(f"Qt: {message}")
    elif mode == QtMsgType.QtCriticalMsg:
        logger.error(f"Qt: {message}")
    elif mode == QtMsgType.QtFatalMsg:
        logger.critical(f"Qt: {message}")
    else:
        logger.debug(f"Qt: {message}")


class _StartupRelay(QObject):
    finished = pyqtSignal()


def _run_startup_task(task) -> None:
    """Run blocking startup work off the GUI thread while keeping Splash responsive."""
    loop = QEventLoop()
    relay = _StartupRelay()
    relay.finished.connect(loop.quit)
    errors: list[BaseException] = []

    def _runner() -> None:
        try:
            task()
        except BaseException as exc:  # noqa: BLE001 - re-raise on main thread
            errors.append(exc)
        finally:
            relay.finished.emit()

    threading.Thread(target=_runner, daemon=True).start()
    loop.exec()
    if errors:
        raise errors[0]


def _prepare_databases() -> None:
    from src.backend.analysis.opening_db import OpeningDB
    from src.backend.storage.game_history import GameHistoryManager

    GameHistoryManager()
    opening_db = OpeningDB(str(Path(get_user_data_dir()) / "openings.db"))
    try:
        opening_db.initialize(get_resource_path("assets/openings"))
    finally:
        opening_db.close()


def _warm_font_cache() -> None:
    import matplotlib.font_manager  # noqa: F401 - builds MPL fontlist cache


def main():
    qInstallMessageHandler(qt_message_handler)

    # Set Windows AppUserModelID to ensure taskbar icon displays correctly
    if sys.platform == "win32":
        try:
            import ctypes

            from src.constants import APP_VERSION

            myappid = f"com.imutkarsht.chessanalyzerpro.{APP_VERSION}"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
        except Exception:
            pass

    logger.info("Application starting...")
    try:
        app = QApplication(sys.argv)
        app.setStyle("Fusion")

        # Activate the interface language once, before any window is built.
        # Changing app_language takes effect on the next launch.
        from src.i18n import initialize as initialize_i18n

        initialize_i18n()

        from src.gui.theme import ThemeManager
        from src.utils.config import ConfigManager

        boot_cfg = ConfigManager()
        ThemeManager.apply_typography_preferences(
            boot_cfg.ui_text_scale,
            boot_cfg.ui_font_family,
            apply=False,
        )
        ThemeManager.apply_app_stylesheet()

        # One tooltip surface for the whole app. Existing setToolTip() call
        # sites keep emitting Qt's ToolTip event; the manager replaces the
        # native chrome and owns dismissal, keyboard focus, and placement.
        from src.gui.components import TooltipManager

        tooltip_manager = TooltipManager.instance(app).install()
        app.aboutToQuit.connect(tooltip_manager.shutdown)

        # One wheel router for the whole app: every page, dialog and popup
        # inherits eased, pixel-precise scrolling without per-view wiring.
        from src.gui.utils.smooth_scroll import install_smooth_scrolling

        install_smooth_scrolling(app)

        # Resource paths
        logo_path = get_resource_path(APP_LOGO_PATH)

        # Set App Icon
        if os.path.exists(logo_path):
            from PyQt6.QtGui import QIcon

            app.setWindowIcon(QIcon(logo_path))
            logger.debug(f"App icon set from: {logo_path}")
        else:
            logger.warning(f"App icon not found at: {logo_path}")

        # --- Splash Screen Start ---
        from src.gui.dialogs import SplashScreen

        splash = SplashScreen(logo_path)
        splash.show()

        # Process events to ensure splash is painted
        app.processEvents()

        splash.update_progress(20, "Loading configuration...")
        app.processEvents()

        splash.update_progress(35, "Checking & migrating database...")
        app.processEvents()
        _run_startup_task(_prepare_databases)

        splash.update_progress(55, "Initializing core engine...")
        app.processEvents()

        # The first launch rebuilds matplotlib's font cache; warm it off the
        # GUI thread after Splash is visible so the window never appears frozen.
        mpl_cache_dir = Path(os.environ["MPLCONFIGDIR"])
        has_font_cache = any(mpl_cache_dir.glob("fontlist-*.json"))
        splash_msg = (
            "Preparing charts & analytics..."
            if has_font_cache
            else "Building chart font cache (one-time)..."
        )
        splash.update_progress(70, splash_msg)
        app.processEvents()
        if not has_font_cache:
            _run_startup_task(_warm_font_cache)
        import src.gui.views.metrics_view  # noqa: F401 - warm matplotlib/card imports

        splash.update_progress(85, "Loading user interface...")
        app.processEvents()
        from src.gui.main_window import MainWindow

        window = MainWindow()

        splash.update_progress(95, "Starting up...")
        app.processEvents()

        # macOS Gatekeeper self-fix (only when bundled as .app)
        if getattr(sys, "frozen", False) and sys.platform == "darwin":
            app_bundle = os.path.dirname(sys.executable)
            while not app_bundle.endswith(".app") and app_bundle != "/":
                app_bundle = os.path.dirname(app_bundle)
            if app_bundle.endswith(".app"):
                result = subprocess.run(
                    ["xattr", "-p", "com.apple.quarantine", app_bundle],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if result.returncode == 0 and result.stdout.strip():
                    subprocess.run(
                        ["xattr", "-dr", "com.apple.quarantine", app_bundle],
                        stderr=subprocess.DEVNULL,
                        timeout=5,
                    )
                    logger.info("Gatekeeper: removed quarantine from .app bundle")

        # First-run setup wizard
        has_completed_setup = window.config_manager.get("setup_completed")
        has_engine = resolve_engine_path(window.config_manager) is not None
        needs_setup = not has_completed_setup or not has_engine
        if needs_setup:
            # Finish splash before opening the wizard so it doesn't hang
            splash.update_progress(100, "Starting setup...")
            splash.finish(window)

            from src.gui.dialogs.setup_wizard import SetupWizard

            wizard = SetupWizard(window.config_manager)
            if wizard.exec() == QDialog.DialogCode.Accepted:
                wizard.accepted_data()
                logger.info("Setup wizard completed successfully")

                # Reload config to make sure all config instances share the same state
                window.config_manager.reload_config()
                window.refresh_theme()

                # Update MainWindow's engine path and re-initialize analyzer/engine
                new_path = resolve_engine_path(window.config_manager)
                if new_path:
                    window.engine_path = new_path
                    from src.backend.analysis.analyzer import Analyzer
                    from src.backend.analysis.engine import EngineManager

                    try:
                        window.analyzer = Analyzer(
                            EngineManager(
                                window.engine_path, config_manager=window.config_manager
                            )
                        )
                        if hasattr(window, "move_list_panel"):
                            window.move_list_panel.update_engine_path(new_path)
                        logger.info(
                            "MainWindow: Engine and analyzer re-initialized successfully after setup wizard."
                        )
                    except Exception as e:
                        logger.error(
                            f"MainWindow: Failed to initialize engine after setup wizard: {e}"
                        )

                if hasattr(window, "settings_view") and hasattr(
                    window.settings_view, "reload_from_config"
                ):
                    window.settings_view.reload_from_config()
            else:
                logger.info("Setup wizard skipped")
            window._refresh_engine_status()

        # Show Main Window
        window.show()

        # Prewarm the metrics dashboard shell after the event loop starts so
        # the first Stats tab click serves cached stats instantly.
        QTimer.singleShot(0, window._ensure_metrics_view)

        if not needs_setup:
            splash.update_progress(100, "Done!")
            splash.finish(window)
        # --- Splash Screen End ---

        logger.info("MainWindow shown. Application ready.")
        exit_code = app.exec()
        logger.info(f"Application exiting with code: {exit_code}")
        sys.exit(exit_code)
    except Exception as e:
        logger.critical(f"Unhandled exception: {e}", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    # Required before spawning the PGN export process in a PyInstaller build.
    multiprocessing.freeze_support()
    main()
