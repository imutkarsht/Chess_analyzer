from pathlib import Path

from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QIcon

from src.utils.logger import logger
from src.utils.path_utils import get_resource_path
from src.utils.sound_events import SOUND_EVENTS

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
        # Each sound is backed by a small pool of QSoundEffect instances so
        # that rapid retriggers (e.g. stepping through a game move by move)
        # do not collide with a still-playing instance. A single QSoundEffect
        # silently drops reentrant play() calls while it is still busy, which
        # previously caused the move sound to be inaudible from the 4th step
        # onwards.
        self.SOUND_POOL_SIZE = 4
        self.sounds = {}              # name -> list[QSoundEffect]
        self._sound_index = {}        # name -> next pool index (round-robin)
        # ConfigManager is cached once: its config dict is shared at class
        # level, so live settings changes remain visible without re-creating
        # the instance (and its SecretStore) on every play.
        self._config = None        # Mappings
        self.icon_map = CLASSIFICATION_ICONS
        self.sound_map = {name: event.filename for name, event in SOUND_EVENTS.items()}

        # Pre-load sounds
        self._preload_sounds()

    def _preload_sounds(self):
        """Pre-load each sound into a pool of QSoundEffect instances."""
        if not _SOUND_AVAILABLE:
            logger.warning("QtMultimedia is unavailable; sound effects are disabled.")
            return
        for name, filename in self.sound_map.items():
            path = self.sounds_path / filename
            if not path.exists():
                logger.warning(f"Sound file not found: {path}")
                continue
            pool = []
            for _ in range(self.SOUND_POOL_SIZE):
                effect = QSoundEffect()
                effect.setSource(QUrl.fromLocalFile(str(path)))
                effect.setVolume(0.5)
                pool.append(effect)
            self.sounds[name] = pool
            self._sound_index[name] = 0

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

        pool = self.sounds.get(name)
        if not pool:
            return
        idx = self._sound_index[name]
        effect = pool[idx]
        self._sound_index[name] = (idx + 1) % len(pool)
        # Read per play so volume changes apply without rebuilding the pool.
        try:
            volume = config.sound_volume
        except (TypeError, ValueError):
            volume = 50
        effect.setVolume(max(0.0, min(1.0, volume / 100.0)))
        # Explicitly stop first: a QSoundEffect in a still-playing state
        # silently drops reentrant play() calls, so we always reset.
        if effect.isPlaying():
            effect.stop()
        effect.play()

    def play_coaching_sound(self, name: str):
        """Plays a coaching cue, gated by its own opt-in setting."""
        if not _SOUND_AVAILABLE:
            return
        if not self._get_config().sound_coaching_enabled:
            return
        self.play_sound(name)
