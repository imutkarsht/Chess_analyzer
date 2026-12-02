import weakref
from dataclasses import dataclass

from PyQt6 import sip
from PyQt6.QtCore import QEvent, QObject, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QGraphicsDropShadowEffect, QWidget

from src.constants import DEFAULT_ACCENT, DEFAULT_BOARD_THEME
from src.gui.theme.bundle import ThemeBundle
from src.gui.theme.bundles.tinted import (
    build_tinted_dark_palette,
    build_tinted_light_palette,
)
from src.gui.theme.palette import BOARD_THEMES, CLASSIFICATION_COLORS, DARK, LIGHT, ThemePalette
from src.gui.theme.system import OSThemeWatcher, get_system_accent
from src.gui.utils.assets import tick_icon_path


@dataclass
class Elevation:
    blur_radius: int
    x_offset: int
    y_offset: int
    opacity: int


def _rgba(hex_color: str, alpha: float) -> str:
    """Convert a hex token to a QSS rgba() string for translucent states."""
    color = QColor(hex_color)
    return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha:.2f})"


ELEVATIONS = {
    0: Elevation(0, 0, 0, 0),
    1: Elevation(10, 0, 2, 40),
    2: Elevation(16, 0, 4, 60),
    3: Elevation(24, 0, 8, 80),
}


class _TopLevelThemeFilter(QObject):
    """Lazily stamps the compiled theme stylesheet onto new popups/dialogs."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802 - Qt override
        if (
            event.type() == QEvent.Type.Show
            and isinstance(obj, QWidget)
            and obj.isWindow()
            and not obj.property("_skip_global_qss")
            and not ThemeManager.is_scoped_host(obj)
        ):
            ThemeManager.sync_widget_stylesheet(obj)
        return False


class ThemeManager(QObject):
    theme_changed = pyqtSignal(str)
    accent_changed = pyqtSignal(str)

    _instance: "ThemeManager | None" = None

    _current_mode: str = "dark"
    _theme_mode: str = "system"  # "system" | dark/light | a bundle id
    _palette: ThemePalette = DARK
    _accent: str = DEFAULT_ACCENT
    _accent_mode: str = "system"  # "system" | "manual"
    _tint_enabled: bool = False
    _style_revision: int = 0
    _os_watcher: OSThemeWatcher | None = None
    _compiled_qss: str = ""
    _compiled_cache_key: tuple | None = None
    _scoped_hosts: list[weakref.ref[QWidget]] = []
    _top_level_filter: _TopLevelThemeFilter | None = None

    # id -> ThemeBundle; built-ins are registered in theme/__init__.py.
    _bundles: dict[str, "ThemeBundle"] = {}
    _active_bundle_id: str | None = None

    def __init__(self, parent=None):
        super().__init__(parent)
        ThemeManager._instance = self
        self._os_watcher = OSThemeWatcher(self)
        self._os_watcher.color_scheme_changed.connect(self._on_os_scheme_changed)

    def _on_os_scheme_changed(self, mode: str):
        if self._theme_mode == "system":
            self.set_mode(mode)

    @classmethod
    def instance(cls) -> "ThemeManager":
        if cls._instance is not None:
            try:
                cls._instance.objectName()
            except RuntimeError:
                cls._instance = None

        if cls._instance is None:
            cls._instance = ThemeManager()
        return cls._instance

    @classmethod
    def palette(cls) -> ThemePalette:
        return cls._palette

    @classmethod
    def mode(cls) -> str:
        return cls._current_mode

    @classmethod
    def theme_mode(cls) -> str:
        return cls._theme_mode

    @classmethod
    def accent(cls) -> str:
        return cls._accent

    @classmethod
    def accent_mode(cls) -> str:
        return cls._accent_mode

    @classmethod
    def tint_enabled(cls) -> bool:
        return cls._tint_enabled

    @classmethod
    def supports_tint(cls) -> bool:
        """True when the active theme is the built-in Light or Dark theme."""
        return cls._theme_mode in {"light", "dark"} and cls._active_bundle_id in {
            None,
            "light",
            "dark",
        }

    @classmethod
    def _base_palette(cls) -> ThemePalette:
        bundle = cls._active_bundle()
        if bundle is not None:
            return cls._palette_for_bundle(bundle, cls._accent)
        return (DARK if cls._current_mode == "dark" else LIGHT).with_accent(
            cls._accent
        )

    @classmethod
    def _apply_tint(cls, palette: ThemePalette) -> ThemePalette:
        if not cls._tint_enabled or not cls.supports_tint():
            return palette
        if cls._current_mode == "light":
            return build_tinted_light_palette(palette.accent)
        return build_tinted_dark_palette(palette.accent)

    @classmethod
    def set_tint_enabled(cls, enabled: bool, *, apply: bool = True) -> None:
        """Enable or disable accent-tinted surfaces for the current theme."""
        enabled = bool(enabled)
        if cls._tint_enabled == enabled:
            return
        cls._tint_enabled = enabled
        if not apply:
            return
        cls._palette = cls._apply_tint(cls._base_palette())
        cls._bump_style_revision()
        cls.apply_app_stylesheet()
        cls.instance().theme_changed.emit(cls._current_mode)

    @classmethod
    def style_revision(cls) -> int:
        """Monotonic counter bumped whenever generated styles can change."""
        return cls._style_revision

    @classmethod
    def _bump_style_revision(cls) -> None:
        cls._style_revision += 1

    # ------------------------------------------------------------------
    # Theme bundle registry
    # ------------------------------------------------------------------
    @classmethod
    def register_bundle(cls, bundle: "ThemeBundle") -> None:
        """Register a theme bundle. Safe to call at import time from plugins."""
        cls._bundles[bundle.id] = bundle
        # Make the id a valid, persistable ``theme_mode`` value.
        from src.config.settings_schema import register_choice_values

        register_choice_values("theme_mode", [bundle.id])

    @classmethod
    def registered_bundles(cls) -> dict[str, "ThemeBundle"]:
        """All registered bundles, keyed by id (copy; mutate the registry only
        through register_bundle)."""
        return dict(cls._bundles)

    @classmethod
    def active_bundle_id(cls) -> str | None:
        return cls._active_bundle_id

    @classmethod
    def active_bundle_owns_accent(cls) -> bool:
        """True when the active bundle provides its own accent colour."""
        bundle = cls._active_bundle()
        return bool(bundle and bundle.owns_accent)

    @classmethod
    def _active_bundle(cls) -> "ThemeBundle | None":
        if cls._active_bundle_id is None:
            return None
        return cls._bundles.get(cls._active_bundle_id)

    @classmethod
    def _palette_for_bundle(cls, bundle: "ThemeBundle", accent: str) -> ThemePalette:
        """Resolve a bundle palette, honouring accent-aware factories."""
        if bundle.palette_factory is not None:
            return bundle.palette_factory(accent)
        if bundle.owns_accent and accent == bundle.palette.accent:
            # Keep the signature accent ramp (hover/subtle) intact.
            return bundle.palette
        return bundle.palette.with_accent(accent)

    @classmethod
    def preview_palette(cls, bundle_id: str) -> ThemePalette | None:
        """Resolve how a bundle would look without activating it.

        The appearance gallery uses this to paint accurate background,
        surface, and accent swatches. It must never mutate the active theme.
        """
        bundle = cls._bundles.get(bundle_id)
        if bundle is None:
            return None

        accent = cls._accent
        if bundle.owns_accent and cls._active_bundle_id != bundle_id:
            # Activating a signature theme adopts its own accent, so preview
            # it that way unless the user has already overridden it live.
            accent = bundle.palette.accent

        if cls._tint_enabled and bundle_id in {"light", "dark"}:
            if bundle_id == "light":
                return build_tinted_light_palette(accent)
            return build_tinted_dark_palette(accent)
        return cls._palette_for_bundle(bundle, accent)

    @classmethod
    def set_bundle(cls, bundle_id: str) -> None:
        """Activate a registered bundle by id and emit ``theme_changed``."""
        bundle = cls._bundles.get(bundle_id)
        if bundle is None:
            from src.utils.logger import logger

            logger.warning(f"ThemeManager: unknown bundle id '{bundle_id}'")
            return
        cls._active_bundle_id = bundle_id
        cls._theme_mode = bundle_id
        cls._current_mode = bundle.mode
        if bundle.owns_accent:
            cls._accent = bundle.palette.accent
        cls._palette = cls._apply_tint(cls._palette_for_bundle(bundle, cls._accent))
        cls._bump_style_revision()
        cls.apply_app_stylesheet()
        cls.instance().theme_changed.emit(bundle_id)

    @classmethod
    def get_class_color(cls, classification: str) -> str:
        bundle = cls._active_bundle()
        colors = bundle.classification_colors if bundle else CLASSIFICATION_COLORS
        return colors.get(classification, cls._palette.text_primary)

    @classmethod
    def get_board_colors(cls, theme_name: str = DEFAULT_BOARD_THEME) -> dict:
        bundle = cls._active_bundle()
        board_themes = bundle.board_themes if bundle else BOARD_THEMES
        theme = board_themes.get(theme_name) or board_themes.get(DEFAULT_BOARD_THEME) or {}
        fallback = BOARD_THEMES[DEFAULT_BOARD_THEME]
        dark = theme.get("dark") or fallback["dark"]
        light = theme.get("light") or fallback["light"]
        if dark == "dynamic":
            dark = cls._accent
        return {"dark": dark, "light": light}

    @classmethod
    def set_theme_mode(cls, mode: str):
        """Set theme mode: 'system', 'dark', 'light', or a bundle id."""
        cls._theme_mode = mode
        if mode == "system":
            detected = OSThemeWatcher.current_scheme()
            cls.set_mode(detected)
        elif mode in cls._bundles:
            cls.set_bundle(mode)
        else:
            cls.set_mode(mode)

    @classmethod
    def _live_scoped_hosts(cls) -> list[QWidget]:
        live: list[QWidget] = []
        kept: list[weakref.ref[QWidget]] = []
        for ref in cls._scoped_hosts:
            host = ref()
            if host is not None and not sip.isdeleted(host):
                live.append(host)
                kept.append(ref)
        cls._scoped_hosts = kept
        return live

    @classmethod
    def has_scoped_hosts(cls) -> bool:
        return bool(cls._live_scoped_hosts())

    @classmethod
    def is_scoped_host(cls, widget: QWidget) -> bool:
        return any(host is widget for host in cls._live_scoped_hosts())

    @classmethod
    def register_scoped_host(cls, host: QWidget) -> None:
        """Opt a multi-page window into per-shell + active-page QSS updates."""
        from PyQt6.QtWidgets import QApplication

        if cls.is_scoped_host(host):
            return
        ref = weakref.ref(host)
        cls._scoped_hosts.append(ref)
        host.destroyed.connect(lambda *_args, r=ref: cls._drop_host_ref(r))

        app = QApplication.instance()
        if app is not None:
            if cls._top_level_filter is None:
                cls._top_level_filter = _TopLevelThemeFilter(app)
                app.installEventFilter(cls._top_level_filter)
            if app.styleSheet():
                app.setStyleSheet("")

    @classmethod
    def _drop_host_ref(cls, ref: weakref.ref[QWidget]) -> None:
        cls._scoped_hosts = [item for item in cls._scoped_hosts if item is not ref]

    @classmethod
    def unregister_scoped_host(cls, host: QWidget) -> None:
        cls._scoped_hosts = [
            ref
            for ref in cls._scoped_hosts
            if (item := ref()) is not None and item is not host and not sip.isdeleted(item)
        ]

    @classmethod
    def sync_widget_stylesheet(cls, widget: QWidget | None, *, force: bool = False) -> None:
        """Apply the compiled stylesheet to ``widget`` only when its revision is stale."""
        if widget is None or sip.isdeleted(widget):
            return
        rev = cls._style_revision
        if not force and getattr(widget, "_theme_qss_revision", -1) == rev:
            return
        widget.setStyleSheet(cls.compiled_stylesheet())
        widget._theme_qss_revision = rev

    @classmethod
    def compiled_stylesheet(cls) -> str:
        """Compile and cache the application QSS string for the current palette."""
        import os

        from PyQt6.QtWidgets import QApplication

        from src.gui.styles import Styles
        from src.utils.logger import logger
        from src.utils.path_utils import get_resource_path

        app = QApplication.instance()
        ui_family = app.font().family() if app is not None else ""
        ui_font = f'"{ui_family}"' if ui_family else "Helvetica, Arial, sans-serif"
        p = cls._palette
        cache_key = (
            cls._style_revision,
            ui_font,
            p,
            cls._active_bundle_id,
        )
        if cls._compiled_cache_key == cache_key and cls._compiled_qss:
            return cls._compiled_qss

        qss_path = os.path.join(os.path.dirname(__file__), "theme_template.qss")
        if not os.path.exists(qss_path):
            qss_path = get_resource_path("src/gui/theme/theme_template.qss")

        template_qss = ""
        try:
            with open(qss_path, encoding="utf-8") as f:
                template = f.read()

            tick_path = tick_icon_path()
            danger_fill = Styles.COLOR_DANGER_FILL
            danger_text = Styles.COLOR_DANGER_TEXT
            on_danger = Styles.COLOR_ON_DANGER

            template_qss = template.format(
                BACKGROUND=p.background,
                SURFACE=p.surface,
                SURFACE_LIGHT=p.surface_light,
                SURFACE_CARD=p.surface_card,
                BORDER=p.border,
                BORDER_LIGHT=p.border_light,
                HIGHLIGHT=p.highlight,
                TEXT_PRIMARY=p.text_primary,
                TEXT_SECONDARY=p.text_secondary,
                TEXT_MUTED=p.text_muted,
                TOOLTIP_SURFACE=p.tooltip_surface,
                TOOLTIP_TEXT=p.tooltip_text,
                TOOLTIP_BORDER=p.tooltip_border,
                ACCENT=p.ui_accent,
                ACCENT_HOVER=p.accent_hover,
                ACCENT_SUBTLE=p.accent_subtle,
                DANGER=danger_fill,
                DANGER_TEXT=danger_text,
                DANGER_SUBTLE=Styles.rgba(danger_text, 0.12),
                DANGER_SUBTLE_HOVER=Styles.rgba(danger_text, 0.18),
                DANGER_SUBTLE_PRESSED=Styles.rgba(danger_text, 0.24),
                BRILLIANT=cls.get_class_color("Brilliant"),
                PRESET_GREEN=Styles.COLOR_RESULT_WIN,
                PRESET_AMBER=Styles.COLOR_ENGINE_BUSY,
                PRESET_VIOLET=Styles.COLOR_BRILLIANT,
                PRESET_GREEN_SUBTLE=Styles.rgba(Styles.COLOR_RESULT_WIN, 0.10),
                PRESET_AMBER_SUBTLE=Styles.rgba(Styles.COLOR_ENGINE_BUSY, 0.10),
                PRESET_VIOLET_SUBTLE=Styles.rgba(Styles.COLOR_BRILLIANT, 0.10),
                DANGER_HOVER=p.danger_hover,
                DANGER_PRESSED=p.danger_pressed,
                ON_ACCENT=p.on_accent,
                ON_DANGER=on_danger,
                MONO_FONT=Styles.MONO_FONT_FAMILY,
                UI_FONT=ui_font,
                SURFACE_LIGHT_55=_rgba(p.surface_light, 0.55),
                TICK_PATH=tick_path,
            )
        except Exception as e:
            logger.error(f"Failed to load app stylesheet template from {qss_path}: {e}")

        # Typography is always applied, even if the template is missing, so
        # labels keep their roles, sizes, and semantic tones.
        typography_qss = Styles.get_typography_qss()
        bundle = cls._active_bundle()
        extra = bundle.extra_qss if bundle and bundle.extra_qss else ""
        compiled = template_qss + "\n" + typography_qss + "\n" + extra
        cls._compiled_qss = compiled
        cls._compiled_cache_key = cache_key
        return compiled

    @classmethod
    def apply_app_stylesheet(cls):
        """Apply the compiled stylesheet globally or only to live popups when scoped."""
        from PyQt6.QtWidgets import QApplication

        qss = cls.compiled_stylesheet()
        app = QApplication.instance()
        if not app:
            return
        if cls.has_scoped_hosts():
            for top in app.topLevelWidgets():
                if (
                    top.isVisible()
                    and not top.property("_skip_global_qss")
                    and not cls.is_scoped_host(top)
                ):
                    cls.sync_widget_stylesheet(top)
            return
        app.setStyleSheet(qss)

    @classmethod
    def set_mode(cls, mode: str, force: bool = True):
        if not force and mode == cls._current_mode:
            return
        cls._current_mode = mode
        bundle = cls._bundles.get(mode)
        if bundle is not None:
            cls._active_bundle_id = mode
            cls._palette = cls._apply_tint(
                cls._palette_for_bundle(bundle, cls._accent)
            )
        else:
            cls._active_bundle_id = None
            cls._palette = cls._apply_tint(
                (DARK if mode == "dark" else LIGHT).with_accent(cls._accent)
            )
        cls._bump_style_revision()
        cls.apply_app_stylesheet()
        instance = cls.instance()
        instance.theme_changed.emit(mode)

    @classmethod
    def toggle_mode(cls):
        cls.set_mode("light" if cls._current_mode == "dark" else "dark")

    @classmethod
    def set_accent_mode(cls, mode: str):
        """Set accent mode: 'system' or 'manual'."""
        cls._accent_mode = mode
        if mode == "system":
            detected = get_system_accent()
            if detected:
                cls.set_accent(detected)

    @classmethod
    def set_accent(cls, hex_color: str):
        if not hex_color:
            hex_color = get_system_accent() or (
                DARK.accent if cls._current_mode == "dark" else LIGHT.accent
            )
        cls._accent = hex_color
        bundle = cls._active_bundle()
        if bundle is not None:
            cls._palette = cls._apply_tint(
                cls._palette_for_bundle(bundle, hex_color)
            )
        else:
            cls._palette = cls._apply_tint(cls._palette.with_accent(hex_color))
        cls._bump_style_revision()
        cls.apply_app_stylesheet()
        instance = cls.instance()
        instance.accent_changed.emit(hex_color)

    @classmethod
    def refresh_system_accent(cls):
        """Re-read system accent and apply if in system mode."""
        if cls._accent_mode == "system":
            detected = get_system_accent(force=True)
            if detected:
                cls.set_accent(detected)

    @classmethod
    def drop_shadow(cls, elevation: int = 1) -> QGraphicsDropShadowEffect:
        elev = ELEVATIONS.get(elevation, ELEVATIONS[1])
        shadow = QGraphicsDropShadowEffect()
        shadow.setBlurRadius(elev.blur_radius)
        shadow.setOffset(elev.x_offset, elev.y_offset)
        shadow.setColor(QColor(0, 0, 0, elev.opacity))
        return shadow

    @classmethod
    def apply_elevation(cls, widget, elevation: int = 1):
        shadow = cls.drop_shadow(elevation)
        widget.setGraphicsEffect(shadow)
