# SPDX-License-Identifier: GPL-3.0-only
"""User sound-pack import, validation, discovery, and deletion."""

from __future__ import annotations

import wave

import numpy as np
import pytest

import src.utils.sound_packs as sound_packs
from src.utils.sound_events import SOUND_EVENTS, SOUND_THEMES
from src.utils.sound_packs import (
    delete_pack,
    get_user_packs_dir,
    import_pack_from_folder,
    scan_user_packs,
    validate_pack_folder,
)


def _write_wav(path, samples: int = 100):
    signal = (np.random.default_rng(1).uniform(-0.5, 0.5, samples) * 32767).astype(
        np.int16
    )
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(signal.tobytes())


@pytest.fixture
def packs_dir(tmp_path, monkeypatch):
    """Isolated user-data directory so tests never touch real packs."""
    data_dir = tmp_path / "userdata"
    monkeypatch.setattr(sound_packs, "get_user_data_dir", lambda: str(data_dir))
    data_dir.mkdir()
    yield data_dir
    # register_choice_values leaks pack names between tests via the schema's
    # runtime-extras set; nothing to undo here since packs never register
    # during these unit tests.


def test_empty_folder_is_rejected(packs_dir, tmp_path):
    folder = tmp_path / "empty"
    folder.mkdir()
    is_valid, errors = validate_pack_folder(str(folder))
    assert is_valid is False
    assert any("no WAV files" in error for error in errors)


def test_unknown_names_are_reported(packs_dir, tmp_path):
    folder = tmp_path / "pack"
    folder.mkdir()
    _write_wav(folder / "mysong.wav")
    is_valid, errors = validate_pack_folder(str(folder))
    assert is_valid is False
    assert any("Unrecognized names" in error for error in errors)


def test_partial_pack_is_valid(packs_dir, tmp_path):
    """Missing events are fine -- they fall back to the default per event."""
    folder = tmp_path / "partial"
    folder.mkdir()
    _write_wav(folder / "move.wav")
    _write_wav(folder / "capture.wav")
    is_valid, errors = validate_pack_folder(str(folder))
    assert is_valid is True, errors


def test_corrupt_wav_is_rejected(packs_dir, tmp_path):
    folder = tmp_path / "corrupt"
    folder.mkdir()
    (folder / "move.wav").write_bytes(b"this is not a wav file at all")
    is_valid, errors = validate_pack_folder(str(folder))
    assert is_valid is False
    assert any("not a readable WAV" in error for error in errors)


def test_import_registers_pack_and_scan_finds_it(packs_dir, tmp_path):
    folder = tmp_path / "MyPack"
    folder.mkdir()
    for event in SOUND_EVENTS.values():
        _write_wav(folder / event.filename)

    name = import_pack_from_folder(str(folder))

    assert name == "MyPack"
    assert scan_user_packs() == ["MyPack"]
    imported = get_user_packs_dir() / "MyPack"
    assert (imported / "move.wav").exists()
    assert len(list(imported.glob("*.wav"))) == len(SOUND_EVENTS)


def test_import_refuses_reserved_bundled_name(packs_dir, tmp_path):
    """A folder named like a bundled theme registers with a Custom prefix."""
    folder = tmp_path / SOUND_THEMES[1]  # "stone"
    folder.mkdir()
    _write_wav(folder / "move.wav")

    name = import_pack_from_folder(str(folder))

    assert name == f"Custom {SOUND_THEMES[1]}"
    assert scan_user_packs() == [f"Custom {SOUND_THEMES[1]}"]


def test_import_generates_unique_names(packs_dir, tmp_path):
    for suffix in ("", " 2"):
        folder = tmp_path / f"copy{suffix}" if suffix else tmp_path / "copy"
        folder.mkdir()
        _write_wav(folder / "move.wav")
        assert import_pack_from_folder(str(folder)) == f"copy{suffix}".strip()
    assert scan_user_packs() == ["copy", "copy 2"]


def test_delete_pack_removes_only_user_packs(packs_dir, tmp_path):
    folder = tmp_path / "gone"
    folder.mkdir()
    _write_wav(folder / "move.wav")
    import_pack_from_folder(str(folder))

    assert delete_pack("gone") is True
    assert scan_user_packs() == []
    assert not (get_user_packs_dir() / "gone").exists()


def test_delete_refuses_bundled_and_unknown_names(packs_dir):
    for name in (*SOUND_THEMES, "never imported"):
        assert delete_pack(name) is False
    assert not get_user_packs_dir().joinpath("stone").exists()


def test_delete_refuses_path_escape(packs_dir):
    assert delete_pack("../classic_wood") is False
