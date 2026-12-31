from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QIcon

from src.config.settings_schema import register_choice_values
from src.utils.logger import logger
from src.utils.path_utils import get_resource_path
from src.utils.sound_events import (
    DEFAULT_SOUND_THEME,
    SOUND_EVENTS,
    SOUND_THEMES,
    resolve_selected_move_sound,
)
from src.utils.sound_packs import get_user_packs_dir, scan_user_packs

try:
    from PyQt6.QtMultimedia import QSoundEffect

    _SOUND_AVAILABLE = True
except ImportError:
    QSoundEffect = None
    _SOUND_AVAILABLE = False

CLASSIFICATION_ICONS = {
    "Brilliant": "brilliant.svg",
    "Great": "great_find.svg",
    "Best": "best_v2.svg",
    "Excellent": "excellent.svg",
    "Good": "good.svg",
    "Book": "book.svg",
    "Inaccuracy": "inaccuracy.svg",
    "Mistake": "mistake.svg",
    "Miss": "missed_win.svg",
    "Blunder": "blunder.svg",
}


class ResourceManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True

        # Base paths
        self.assets_dir = Path(get_resource_path("assets"))
        logger.info(f"ResourceManager: Assets dir resolved to: {self.assets_dir}")

        self.images_path = self.assets_dir / "images"
        self.sounds_path = self.assets_dir / "sounds"

        logger.info(f"ResourceManager: Images path: {self.images_path}")
        if not self.images_path.exists():
            logger.error("ResourceManager: Images path does not exist!")
        else:
            try:
                files = list(self.images_path.iterdir())
                logger.info(f"ResourceManager: Found {len(files)} files in images path")
            except Exception as e:
                logger.error(f"ResourceManager: Failed to list images path: {e}")

        # Cache
        self._icon_cache = {}
        # Voice pool per (theme, event). Rapid stepping retriggers the same
        # cue faster than it finishes; a fixed pool with oldest-steal keeps
        # that graceful: up to SOUND_POOL_SIZE instances overlap naturally
        # (like lichess/Howler), and a wrap stops the oldest instance so
        # the newest play always wins -- nothing dropped, nothing stacked.
        # The size follows the big-app rule: pool x fastest retrigger must
        # exceed the longest frequent cue. The slowest voice is the soft
        # felt pat (200 ms) and key autorepeat is ~30 ms, so 6 x 30 ms =
        # 180 ms lands the steal inside the cue's gated fade-to-zero tail.
        self.SOUND_POOL_SIZE = 6
        self.sounds = {}              # theme -> name -> list[QSoundEffect]
        self._sound_index = {}        # (theme, name) -> next pool index
        self._missing_events = set()  # (theme, name) known missing on disk
        self._active_theme = None
        # ConfigManager is cached once: its config dict is shared at class
        # level, so live settings changes remain visible without re-creating
        # the instance (and its SecretStore) on every play.
        self._config = None        # Mappings
        self.icon_map = CLASSIFICATION_ICONS
        self.sound_map = {name: event.filename for name, event in SOUND_EVENTS.items()}

        # Register imported user packs without creating QSoundEffect instances
        # at startup; voice pools are built lazily on first play per theme.
        self._register_user_packs()

    def _register_user_packs(self) -> None:
        """Discover imported user packs so config validation accepts them."""
        if not _SOUND_AVAILABLE:
            logger.warning("QtMultimedia is unavailable; sound effects are disabled.")
            return
        user_packs = scan_user_packs()
        if user_packs:
            # Imported pack names become valid sound_theme values so they
            # survive ConfigManager validation and a restart.
            register_choice_values("sound_theme", user_packs)

    def _theme_dir(self, theme: str) -> Path:
        if theme in SOUND_THEMES:
            return self.sounds_path / theme
        return get_user_packs_dir() / theme

    def _ensure_event_pool(self, theme: str, name: str):
        """Lazily build and cache one event's voice pool for a theme."""
        pools = self.sounds.get(theme)
        if pools is not None and name in pools:
            return pools[name]
        if (theme, name) in self._missing_events:
            return None
        filename = self.sound_map.get(name)
        if not filename:
            return None
        theme_dir = self._theme_dir(theme)
        bundled = theme in SOUND_THEMES
        if not theme_dir.exists():
            if bundled:
                logger.warning(f"Sound theme directory not found: {theme_dir}")
            self._missing_events.add((theme, name))
            return None
        path = theme_dir / filename
        if not path.exists():
            if bundled:
                logger.warning(f"Sound file not found: {path}")
            # Partial user packs are legitimate: missing events fall
            # back to the default pack per event at play time.
            self._missing_events.add((theme, name))
            return None
        pool = []
        for _ in range(self.SOUND_POOL_SIZE):
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(str(path)))
            effect.setVolume(0.5)
            pool.append(effect)
        self.sounds.setdefault(theme, {})[name] = pool
        self._sound_index[(theme, name)] = 0
        return pool

    def _release_theme(self, theme: str) -> None:
        """Stop and release all cached QSoundEffect pools for one theme."""
        pools = self.sounds.pop(theme, None)
        if not pools:
            return
        for name, pool in pools.items():
            self._sound_index.pop((theme, name), None)
            for effect in pool:
                try:
                    if effect.isPlaying():
                        effect.stop()
                except Exception:
                    pass
                delete_later = getattr(effect, "deleteLater", None)
                if callable(delete_later):
                    delete_later()

    def _release_all_pools(self) -> None:
        for theme in list(self.sounds):
            self._release_theme(theme)
        self._sound_index = {}
        self._missing_events = set()
        self._active_theme = None

    def reload_packs(self):
        """Release cached pools and re-scan user packs after import or delete."""
        self._release_all_pools()
        self._register_user_packs()

    def get_icon(self, name: str) -> QIcon:
        """Returns QIcon for the given classification name."""
        if name not in self.icon_map:
            return QIcon()

        if name in self._icon_cache:
            return self._icon_cache[name]

        filename = self.icon_map[name]
        path = self.images_path / filename

        if not path.exists():
            logger.error(f"Icon file not found: {path}")
            return QIcon()

        icon = QIcon(str(path))
        if icon.isNull():
            logger.error(f"Failed to load icon from {path}")

        self._icon_cache[name] = icon
        return icon

    def _get_config(self):
        """The shared ConfigManager, created lazily on first playback."""
        if self._config is None:
            from src.utils.config import ConfigManager

            self._config = ConfigManager()
        return self._config

    def _category_settings_key(self, name: str) -> str:
        """Settings prefix for an event's category.

        Every event belongs to exactly one category, so one cue is never
        governed by two switches. Coaching has its own category, which is
        also its opt-in setting.
        """
        spec = SOUND_EVENTS.get(name)
        if spec is None:
            return "sound_feedback"
        return f"sound_{spec.category}"

    def _category_enabled(self, config, name: str) -> bool:
        """Whether the event's category is switched on."""
        if SOUND_EVENTS.get(name) is None:
            return True
        return bool(getattr(config, f"{self._category_settings_key(name)}_enabled", True))

    def _effective_volume(self, config, name: str) -> float:
        """The single master volume, clamped to [0, 1]."""
        try:
            volume = config.sound_volume
        except (TypeError, ValueError):
            volume = 50
        return max(0.0, min(1.0, volume / 100.0))

    def _resolve_pool(self, name: str, theme: str):
        """Lazily resolve one event's pool, falling back to the default pack."""
        pool = self._ensure_event_pool(theme, name)
        if pool is not None:
            return theme, pool
        if theme != DEFAULT_SOUND_THEME:
            return DEFAULT_SOUND_THEME, self._ensure_event_pool(
                DEFAULT_SOUND_THEME, name
            )
        return theme, None

    def _emit(self, config, name: str, theme: str) -> None:
        """Resolve, release inactive themes on switch, and trigger one instance."""
        if (
            self._active_theme is not None
            and self._active_theme != theme
            and self._active_theme != DEFAULT_SOUND_THEME
        ):
            self._release_theme(self._active_theme)
        elif (
            self._active_theme == DEFAULT_SOUND_THEME
            and theme != DEFAULT_SOUND_THEME
            and theme in SOUND_THEMES
        ):
            self._release_theme(DEFAULT_SOUND_THEME)
        self._active_theme = theme

        resolved_theme, pool = self._resolve_pool(name, theme)
        if not pool:
            return
        idx = self._sound_index[(resolved_theme, name)]
        effect = pool[idx]
        self._sound_index[(resolved_theme, name)] = (idx + 1) % len(pool)
        effect.setVolume(self._effective_volume(config, name))
        # Explicitly stop first: a QSoundEffect in a still-playing state
        # silently drops reentrant play() calls, so we always reset.
        if effect.isPlaying():
            effect.stop()
        effect.play()

    def play_sound(self, name: str):
        """Plays the sound for the given event name using QSoundEffect.

        Uses a round-robin pool so that consecutive triggers of the same
        event (common while stepping through a game) do not collide with
        a still-playing instance of the same sound.
        """
        if not _SOUND_AVAILABLE:
            return

        config = self._get_config()
        if not config.sound_enabled:
            return
        if not self._category_enabled(config, name):
            return

        self._emit(config, name, getattr(config, "sound_theme", DEFAULT_SOUND_THEME))

    def preview_sound(self, name: str, theme: str | None = None):
        """Audition one event from the settings card, ignoring enable gates.

        Volume math still applies, so the preview is what playback would
        sound like; the currently selected theme is used unless overridden.
        """
        if not _SOUND_AVAILABLE:
            return
        config = self._get_config()
        if theme is None:
            theme = getattr(config, "sound_theme", DEFAULT_SOUND_THEME)
        self._emit(config, name, theme)

    def play_selected_move_sound(
        self, fen_before: str, san: str, classification: str | None = None
    ):
        """Plays exactly one cue for a move shown in review navigation.

        A move can be several things at once (a brilliant promotion
        checkmate); stacking a cue per fact is audio mush, so the unified
        resolver picks the single most newsworthy event. Coaching is gated
        by its own opt-in setting here, keeping navigation call sites dumb.
        """
        if not _SOUND_AVAILABLE:
            return
        event = resolve_selected_move_sound(
            fen_before,
            san,
            classification,
            coaching_enabled=self._get_config().sound_coaching_enabled,
        )
        self.play_sound(event)
