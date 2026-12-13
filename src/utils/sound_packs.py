# SPDX-License-Identifier: GPL-3.0-only
"""User-imported sound packs: discovery, validation, import, and removal.

Mirrors the piece-theme import flow. A user picks a folder of WAV files named
after registry events (move.wav, capture.wav, ...); it is copied into the user
data directory and from then on behaves exactly like a bundled theme.
Missing events simply fall back to the default pack per event, so partial
packs are fine.

The app ships only its own CC0 synthesis. Imported packs are the user's files
and remain their licence responsibility; nothing imported is ever bundled or
redistributed.
"""

from __future__ import annotations

import shutil
import wave
from pathlib import Path

from src.utils.logger import logger
from src.utils.path_utils import get_user_data_dir
from src.utils.sound_events import SOUND_EVENTS, SOUND_THEMES

USER_PACKS_DIR_NAME = "sound_themes"

_REGISTRY_FILES = frozenset(event.filename for event in SOUND_EVENTS.values())


def get_user_packs_dir() -> Path:
    """Return the user sound-pack directory, creating it if necessary."""
    packs_dir = Path(get_user_data_dir()) / USER_PACKS_DIR_NAME
    packs_dir.mkdir(parents=True, exist_ok=True)
    return packs_dir


def validate_pack_folder(folder_path: str) -> tuple[bool, list[str]]:
    """Check a candidate pack folder: recognized names, readable WAVs.

    Partial packs are valid -- missing events fall back to the default pack
    per event -- but unrecognized file names are reported so the user learns
    the accepted set, and unreadable WAVs are refused.
    """
    errors: list[str] = []
    folder = Path(folder_path)
    if not folder.is_dir():
        return False, [f"{folder} is not a folder"]

    wav_files = sorted(folder.glob("*.wav"))
    if not wav_files:
        return False, ["The folder contains no WAV files"]

    recognized = 0
    unknown: list[str] = []
    for wav in wav_files:
        if wav.name not in _REGISTRY_FILES:
            unknown.append(wav.name)
            continue
        try:
            with wave.open(str(wav), "rb") as handle:
                if handle.getnframes() == 0:
                    raise ValueError("empty")
        except (wave.Error, ValueError, EOFError):
            errors.append(f"{wav.name} is not a readable WAV file")
            continue
        recognized += 1

    if unknown:
        errors.append(
            "Unrecognized names (expected event names like move.wav): "
            + ", ".join(unknown)
        )
    if recognized == 0:
        errors.append("No valid event WAV files found")
    return not errors, errors


def scan_user_packs() -> list[str]:
    """Names of imported packs: user-data dirs holding at least one event WAV."""
    packs_dir = get_user_packs_dir()
    names: list[str] = []
    try:
        candidates = sorted(packs_dir.iterdir())
    except OSError as exc:
        logger.error(f"Failed to scan sound packs directory: {exc}")
        return []
    for entry in candidates:
        if not entry.is_dir():
            continue
        try:
            has_event = any(file.name in _REGISTRY_FILES for file in entry.iterdir())
        except OSError:
            continue
        if has_event:
            names.append(entry.name)
    return names


def _unique_pack_name(base_name: str) -> str:
    """Return *base_name* if unused, otherwise append a counter suffix."""
    existing = set(scan_user_packs()) | set(SOUND_THEMES)
    if base_name not in existing:
        return base_name
    counter = 2
    while f"{base_name} {counter}" in existing:
        counter += 1
    return f"{base_name} {counter}"


def import_pack_from_folder(folder_path: str) -> str | None:
    """Validate, copy, and register a user sound-pack folder.

    Returns the pack name, or ``None`` when validation or copying fails.
    Bundled theme names are reserved: importing a folder called "stone"
    registers as "Custom stone" (then "Custom stone 2", ...).
    """
    is_valid, errors = validate_pack_folder(folder_path)
    if not is_valid:
        logger.error(f"Cannot import sound pack: {errors}")
        return None

    source = Path(folder_path)
    base_name = source.resolve().name or "Imported Pack"
    if base_name in SOUND_THEMES:
        base_name = f"Custom {base_name}"

    final_name = _unique_pack_name(base_name)
    dest = get_user_packs_dir() / final_name
    try:
        if dest.is_dir():
            shutil.rmtree(dest)
        elif dest.exists():
            dest.unlink()
        shutil.copytree(source, dest)
    except OSError as exc:
        logger.error(f"Failed to copy sound pack to {dest}: {exc}")
        return None

    logger.info(f"Imported sound pack {final_name!r} from {source}")
    return final_name


def delete_pack(pack_name: str) -> bool:
    """Delete one imported pack folder.

    Bundled themes never live in the user directory, so they are inherently
    not removable here; the resolved parent check refuses anything outside
    the packs directory.
    """
    packs_dir = get_user_packs_dir().resolve()
    target = (packs_dir / pack_name).resolve()
    if target.parent != packs_dir or not target.is_dir():
        logger.error(f"Refusing to delete unsafe sound pack path: {target}")
        return False

    try:
        shutil.rmtree(target)
    except OSError as exc:
        logger.error(f"Failed to delete sound pack {pack_name!r}: {exc}")
        return False

    logger.info(f"Deleted sound pack {pack_name!r}")
    return True


__all__ = [
    "USER_PACKS_DIR_NAME",
    "delete_pack",
    "get_user_packs_dir",
    "import_pack_from_folder",
    "scan_user_packs",
    "validate_pack_folder",
]
