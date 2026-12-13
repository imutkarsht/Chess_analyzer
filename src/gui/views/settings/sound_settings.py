"""Sound feedback settings: pack gallery, category levels, and cue testing."""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from src.gui.components import (
    Button,
    ButtonSize,
    ButtonVariant,
    Card,
    CardGroup,
    CardSelectionIndicator,
    CardSize,
    CardVariant,
    IconLabel,
    InfoButton,
    Label,
    Select,
    SelectOption,
    SelectSize,
    SliderCounter,
    ToastManager,
    confirm_dialog,
    show_info_dialog,
)
from src.gui.resources import ResourceManager
from src.gui.styles import Styles
from src.gui.theme import ThemeManager
from src.gui.theme.typography import TextRole, TextTone
from src.gui.views.settings.components import SettingsBinder, SettingsForm
from src.utils.sound_events import MOVE_SOUND, SOUND_THEMES
from src.utils.sound_packs import (
    delete_pack,
    get_user_packs_dir,
    import_pack_from_folder,
    scan_user_packs,
    validate_pack_folder,
)

# Test-cue order: board cues, then game, feedback, and coaching.
_TEST_EVENTS = (
    (MOVE_SOUND, "Move"),
    ("capture", "Capture"),
    ("check", "Check"),
    ("castle", "Castle"),
    ("promotion", "Promotion"),
    ("game_start", "Game start"),
    ("game_load", "Game load"),
    ("game_end", "Game end"),
    ("analysis_complete", "Analysis done"),
    ("illegal", "Illegal move"),
    ("blunder", "Blunder cue"),
    ("mistake", "Mistake cue"),
    ("brilliant", "Brilliant cue"),
)

_THEME_LABELS = {
    "classic_wood": "Classic Wood",
    "stone": "Stone",
    "soft": "Soft",
}

_PACK_DESCRIPTIONS = {
    "classic_wood": "Warm wooden knocks",
    "stone": "Hard slate clacks",
    "soft": "Gentle felt pads",
}

_PACK_SECTIONS = (
    ("Board", ("move.wav", "capture.wav", "check.wav", "castle.wav", "promotion.wav")),
    ("Game", ("game_start.wav", "game_load.wav", "game_end.wav")),
    ("Feedback", ("analysis_complete.wav", "illegal.wav")),
    ("Coaching", ("brilliant.wav", "mistake.wav", "blunder.wav")),
)

_PACK_HELP_LEAD = (
    "A sound pack is a folder of WAV files named after the app's cues. "
    "Missing files fall back to Classic Wood, so partial packs are fine."
)

_CARD_WIDTH = 156
_CARD_HEIGHT = 134
_GRID_SPACING = 12


def _pack_waveform(wav_path: Path, width: int = 100, height: int = 44) -> QPixmap | None:
    """Draw the pack's move cue as rounded bars on a soft accent chip."""
    try:
        with wave.open(str(wav_path), "rb") as handle:
            if handle.getsampwidth() != 2:
                return None
            channels = handle.getnchannels()
            frames = handle.readframes(handle.getnframes())
    except (OSError, wave.Error, EOFError):
        return None

    samples = np.frombuffer(frames, dtype=np.int16)
    if samples.size == 0:
        return None
    if channels > 1:
        samples = (
            samples.reshape(-1, channels).astype(np.int32).mean(axis=1).astype(np.int16)
        )

    envelope = np.abs(samples.astype(np.float32))
    # Trim the silent playback padding so the shape fills the chip.
    active = np.flatnonzero(envelope > envelope.max() * 0.02)
    if active.size == 0:
        return None
    envelope = envelope[: active[-1] + 1]

    bars = 30
    step = max(1, envelope.size // bars)
    peaks = [
        float(envelope[start : start + step].max())
        for start in range(0, envelope.size, step)
    ][:bars]
    top = max(peaks)
    if top <= 0:
        return None

    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        accent = QColor(ThemeManager.accent())
        chip = QColor(accent)
        chip.setAlpha(24)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(chip)
        painter.drawRoundedRect(QRectF(0, 0, width, height), 12, 12)

        bar_color = QColor(accent)
        bar_color.setAlpha(235)
        painter.setBrush(bar_color)

        inset_x, inset_y = 10.0, 8.0
        slot = (width - inset_x * 2) / len(peaks)
        bar_width = max(2.0, slot * 0.62)
        middle = height / 2.0
        for index, peak in enumerate(peaks):
            bar_height = max(3.0, (peak / top) * (height - inset_y * 2))
            left = inset_x + slot * (index + 0.5) - bar_width / 2.0
            painter.drawRoundedRect(
                QRectF(left, middle - bar_height / 2.0, bar_width, bar_height),
                bar_width / 2.0,
                bar_width / 2.0,
            )
    finally:
        painter.end()
    return pixmap


def _pack_help_content() -> QWidget:
    """Structured body for the pack help dialog: grouped, monospaced names."""
    body = QWidget()
    layout = QVBoxLayout(body)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(12)

    for heading, files in _PACK_SECTIONS:
        group = QWidget()
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(0, 0, 0, 0)
        group_layout.setSpacing(3)
        group_layout.addWidget(Label(heading, role=TextRole.CAPTION_STRONG))
        group_layout.addWidget(
            Label(
                "  ·  ".join(files),
                role=TextRole.MONO,
                size=11,
                tone=TextTone.SECONDARY,
                wrap=True,
            )
        )
        layout.addWidget(group)

    layout.addWidget(
        Label(
            "Use 16-bit PCM WAV files; short cues (half a second or less) work "
            "best. Imported packs are your files — you are responsible for "
            "their licence.",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
    )
    return body


class SoundPackCard(Card):
    """Selectable card previewing one sound pack's waveform."""

    delete_requested = pyqtSignal(str)

    def __init__(
        self,
        name: str,
        display_name: str,
        description: str,
        wav_path: Path,
        *,
        deletable: bool,
        parent=None,
    ) -> None:
        super().__init__(
            card_id=name,
            variant=CardVariant.SUBTLE,
            size=CardSize.COMPACT,
            padding=(10, 10),
            spacing=5,
            radius=12,
            width=_CARD_WIDTH,
            height=_CARD_HEIGHT,
            clickable=True,
            selectable=True,
            selection_indicator=CardSelectionIndicator.RING,
            tooltip=f"Use the {display_name} sound pack",
            accessible_name=f"{display_name} sound pack",
            object_name="SoundPackCard",
            parent=parent,
        )
        self._wav_path = wav_path

        self.preview = IconLabel(size=100, parent=self)
        self.preview.setFixedHeight(48)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.preview.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body_layout.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignHCenter)

        label = Label(display_name, role=TextRole.MICRO, weight=600, parent=self)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body_layout.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)

        caption = Label(
            description,
            role=TextRole.MICRO,
            tone=TextTone.SECONDARY,
            parent=self,
        )
        caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        caption.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.body_layout.addWidget(caption, 0, Qt.AlignmentFlag.AlignHCenter)

        self.delete_button: Button | None = None
        if deletable:
            self.delete_button = Button(
                variant=ButtonVariant.GHOST,
                size=ButtonSize.XS,
                icon="trash-alt",
                icon_position="only",
                danger=True,
                tooltip=f'Delete the "{display_name}" sound pack',
                on_click=lambda: self.delete_requested.emit(name),
                parent=self,
            )
            self.delete_button.setAccessibleName(
                f'Delete the "{display_name}" sound pack'
            )
            self.delete_button.setFixedSize(22, 22)
            self._position_delete_button()
            self.delete_button.raise_()

        self.refresh_preview()

    def refresh_preview(self) -> None:
        """Re-render the waveform in the live accent colour."""
        pixmap = _pack_waveform(self._wav_path)
        if pixmap is not None:
            self.preview.set_icon(pixmap)
            self.preview.setToolTip("")
        else:
            self.preview.set_icon("music")
            self.preview.setToolTip("No readable WAV preview in this pack")

    def _position_delete_button(self) -> None:
        if self.delete_button is None:
            return
        self.delete_button.move(self.width() - 28, 6)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._position_delete_button()


class SoundSettings(QGroupBox):
    """Sound pack gallery, category switches, levels, and cue testing."""

    def __init__(self, config_manager, parent=None):
        super().__init__("Sound && Feedback", parent)
        self.config_manager = config_manager
        self.resource_manager = ResourceManager()
        self.pack_cards: dict[str, SoundPackCard] = {}
        self.pack_group = CardGroup(mode="single", parent=self)
        self.pack_group.card_clicked.connect(self._select_pack)
        self.setProperty("settingsCard", True)
        self.setup_ui()

    def setup_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 8, 0, 0)
        outer.setSpacing(14)

        self.subtitle = Label(
            "Choose how moves, games, and coaching sound.",
            role=TextRole.CAPTION,
            tone=TextTone.SECONDARY,
            wrap=True,
        )
        outer.addWidget(self.subtitle)

        self.pack_container = QWidget()
        Styles.apply_transparent(self.pack_container)
        self.pack_layout = QGridLayout(self.pack_container)
        self.pack_layout.setContentsMargins(0, 0, 0, 0)
        self.pack_layout.setSpacing(_GRID_SPACING)
        self.pack_layout.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop
        )
        outer.addWidget(self.pack_container)

        self.import_pack_button = Button(
            "Import Pack...",
            ButtonVariant.FILLED,
            icon="folder-open",
            tooltip="Import a folder of WAV files as a sound pack",
            on_click=self.import_pack,
            parent=self,
        )
        self.import_pack_button.setMaximumWidth(170)

        self.pack_help_button = InfoButton(
            "What files does a sound pack need?",
            on_click=self.show_pack_help,
            parent=self,
        )

        import_row = QWidget()
        Styles.apply_transparent(import_row)
        import_layout = QHBoxLayout(import_row)
        import_layout.setContentsMargins(0, 0, 0, 0)
        import_layout.setSpacing(6)
        import_layout.addWidget(self.import_pack_button)
        import_layout.addWidget(self.pack_help_button)
        import_layout.addStretch(1)
        outer.addWidget(import_row, 0, Qt.AlignmentFlag.AlignLeft)

        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet(Styles.get_divider_style())
        outer.addWidget(divider)

        self.form = SettingsForm(self)
        self.binder = SettingsBinder(self.config_manager, self.form, self)
        outer.addWidget(self.form)

        self.sound_checkbox = self.binder.add("sound_enabled")
        self.board_checkbox = self.binder.add("sound_board_enabled")
        self.game_checkbox = self.binder.add("sound_game_enabled")
        self.feedback_checkbox = self.binder.add("sound_feedback_enabled")
        self.coaching_checkbox = self.binder.add("sound_coaching_enabled")

        self.volume_input = SliderCounter(0, 100, step=5, parent=self)
        self.volume_input.setMaximumWidth(220)
        self.binder.add(
            "sound_volume",
            self.volume_input,
            hint="One volume for every cue (0–100).",
            width=None,
        )

        self.form.add_row(
            "Test cue",
            self._build_test_row(),
            hint="Audition a cue with the current pack and volume.",
            width=None,
        )

        self._build_pack_cards()

    # ------------------------------------------------------------------
    # Test cue row
    # ------------------------------------------------------------------
    def _build_test_row(self) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.test_event_select = Select(
            [SelectOption(label, event) for event, label in _TEST_EVENTS],
            value=MOVE_SOUND,
            size=SelectSize.SM,
            min_width=170,
            on_change=lambda _value: self._preview_current(),
            accessible_name="Sound cue to test",
            parent=self,
        )
        layout.addWidget(self.test_event_select)

        self.test_play_button = Button(
            "Play",
            variant=ButtonVariant.TONAL,
            size=ButtonSize.SM,
            icon="play",
            tooltip="Play the selected cue with the current pack and volume",
            on_click=self._preview_current,
            parent=self,
        )
        layout.addWidget(self.test_play_button)
        layout.addStretch(1)
        return row

    def _preview_current(self) -> None:
        self.resource_manager.preview_sound(self.test_event_select.current_value())

    # ------------------------------------------------------------------
    # Pack gallery
    # ------------------------------------------------------------------
    def _pack_wav_path(self, name: str) -> Path:
        if name in SOUND_THEMES:
            return self.resource_manager.sounds_path / name / "move.wav"
        pack_dir = get_user_packs_dir() / name
        preferred = pack_dir / "move.wav"
        if preferred.exists():
            return preferred
        candidates = sorted(pack_dir.glob("*.wav"))
        return candidates[0] if candidates else preferred

    def _build_pack_cards(self) -> None:
        self.pack_group.clear()
        for card in self.pack_cards.values():
            card.setParent(None)
            card.deleteLater()
        self.pack_cards = {}

        for name in (*SOUND_THEMES, *scan_user_packs()):
            display = _THEME_LABELS.get(name, name)
            description = _PACK_DESCRIPTIONS.get(name, "Imported pack")
            card = SoundPackCard(
                name,
                display,
                description,
                self._pack_wav_path(name),
                deletable=name not in SOUND_THEMES,
                parent=self.pack_container,
            )
            card.delete_requested.connect(self._delete_pack)
            self.pack_group.add_card(card, name)
            self.pack_cards[name] = card

        self._layout_pack_cards()
        self._sync_pack_selection()

    def _layout_pack_cards(self) -> None:
        while self.pack_layout.count():
            self.pack_layout.takeAt(0)
        available = max(self.width() - 40, _CARD_WIDTH)
        columns = max(1, (available + _GRID_SPACING) // (_CARD_WIDTH + _GRID_SPACING))
        for index, card in enumerate(self.pack_cards.values()):
            self.pack_layout.addWidget(card, index // columns, index % columns)

    def _sync_pack_selection(self) -> None:
        theme = self.config_manager.sound_theme
        if theme not in self.pack_cards:
            theme = SOUND_THEMES[0]
            self.config_manager.set("sound_theme", theme)
        self.pack_group.set_selected_ids([theme], emit=False)

    def _select_pack(self, name: str) -> None:
        if name not in self.pack_cards:
            return
        self.pack_group.set_selected_ids([name])
        self.config_manager.set("sound_theme", name)
        self.resource_manager.preview_sound(MOVE_SOUND, theme=name)

    def show_pack_help(self) -> None:
        """Explain the accepted file names and import rules."""
        show_info_dialog(
            self,
            "Custom sound packs",
            _PACK_HELP_LEAD,
            content=_pack_help_content(),
            max_width=560,
        )

    def import_pack(self):
        """Folder picker -> validate -> copy -> register -> activate."""
        folder = QFileDialog.getExistingDirectory(
            self, "Select Sound Pack Folder", "", QFileDialog.Option.ShowDirsOnly
        )
        if not folder:
            return

        is_valid, errors = validate_pack_folder(folder)
        if not is_valid:
            ToastManager.error(self, "Invalid sound pack: " + "; ".join(errors))
            return

        pack_name = import_pack_from_folder(folder)
        if pack_name is None:
            ToastManager.error(self, "Sound pack import failed. Check the logs.")
            return

        self.resource_manager.reload_packs()
        self.config_manager.set("sound_theme", pack_name)
        self._build_pack_cards()
        self.resource_manager.preview_sound(MOVE_SOUND, theme=pack_name)
        ToastManager.success(self, f"Sound pack '{pack_name}' imported and active.")

    def _delete_pack(self, name: str) -> None:
        if name not in scan_user_packs():
            return
        if not confirm_dialog(
            self,
            "Delete Sound Pack",
            f'Delete "{name}"? This cannot be undone.',
            confirm_label="Delete",
            danger=True,
        ):
            return

        if not delete_pack(name):
            ToastManager.error(self, f'Could not delete sound pack "{name}".')
            return

        self.resource_manager.reload_packs()
        if self.config_manager.sound_theme == name:
            self.config_manager.set("sound_theme", SOUND_THEMES[0])
        self._build_pack_cards()
        ToastManager.success(self, f"Sound pack '{name}' deleted.")

    # ------------------------------------------------------------------
    # Lifecycle hooks used by SettingsView
    # ------------------------------------------------------------------
    def reload_from_config(self):
        self.binder.load()
        self._build_pack_cards()

    def set_advanced_visible(self, visible):
        self.binder.set_advanced_visible(visible)

    def refresh_styles(self, *args, **kwargs):
        self.setProperty("settingsCard", True)
        self.form.refresh_styles()
        self.volume_input.refresh_styles()
        for card in self.pack_cards.values():
            card.refresh_preview()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_pack_cards()
