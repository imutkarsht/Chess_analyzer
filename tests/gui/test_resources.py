# SPDX-License-Identifier: GPL-3.0-only
"""Resource manager: pools, themes, category gating, and user packs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import src.gui.resources as resources
from src.utils.sound_events import (
    BLUNDER_SOUND,
    GAME_END_SOUND,
    MOVE_SOUND,
    SOUND_THEME_CLASSIC,
    SOUND_THEME_STONE,
)


class _FakeEffect:
    """A QSoundEffect stand-in with observable state."""

    def __init__(self):
        self.volume = 0.5
        self.playing = False
        self.plays = 0
        self.stopped = 0

    def setSource(self, _url):
        pass

    def setVolume(self, volume):
        self.volume = volume

    def isPlaying(self):
        return self.playing

    def stop(self):
        self.stopped += 1
        self.playing = False

    def play(self):
        self.plays += 1
        self.playing = True


def test_sound_is_disabled_when_qtmultimedia_is_unavailable(qapp, monkeypatch):
    """Headless/minimal Linux installs must still construct the manager."""
    monkeypatch.setattr(resources, "QSoundEffect", None)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", False)
    monkeypatch.setattr(resources.ResourceManager, "_instance", None)

    manager = resources.ResourceManager()

    assert manager.sounds == {}
    manager.play_sound("move")


def test_selected_move_sound_is_gated_and_prioritised(qapp, monkeypatch):
    """Review navigation plays exactly one cue per move, never stacked.

    With coaching off, a blunder-classified plain move still sounds like a
    plain move; with coaching on, the blunder cue replaces it.
    """
    manager = _manager_with_fake_effects(monkeypatch)
    played = []
    monkeypatch.setattr(manager, "play_sound", lambda name: played.append(name))

    disabled = SimpleNamespace(sound_coaching_enabled=False)
    enabled = SimpleNamespace(sound_coaching_enabled=True)
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

    monkeypatch.setattr(manager, "_get_config", lambda: disabled)
    manager.play_selected_move_sound(fen, "e4", classification="Blunder")

    monkeypatch.setattr(manager, "_get_config", lambda: enabled)
    manager.play_selected_move_sound(fen, "e4", classification="Blunder")

    # A mating move beats the coaching annotation even when it is enabled.
    manager.play_selected_move_sound(
        "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1",
        "Re8#",
        classification="Blunder",
    )

    assert played == [MOVE_SOUND, BLUNDER_SOUND, GAME_END_SOUND]


def test_play_sound_routes_to_the_selected_theme(qapp, monkeypatch):
    """The configured theme's pool serves the event, with live switching."""
    manager = _manager_with_fake_effects(monkeypatch)
    config = SimpleNamespace(
        sound_enabled=True, sound_volume=50, sound_theme=SOUND_THEME_STONE
    )
    monkeypatch.setattr(manager, "_get_config", lambda: config)

    manager.play_sound("move")
    manager.play_sound("move")

    assert manager._sound_index[(SOUND_THEME_STONE, "move")] == 2
    assert (SOUND_THEME_CLASSIC, "move") not in manager._sound_index
    assert set(manager.sounds) == {SOUND_THEME_STONE}
    assert set(manager.sounds[SOUND_THEME_STONE]) == {"move"}


def test_unknown_theme_falls_back_to_the_default_pack(qapp, monkeypatch):
    """A corrupt or future theme value must still produce the default cue."""
    manager = _manager_with_fake_effects(monkeypatch)
    config = SimpleNamespace(sound_enabled=True, sound_volume=50, sound_theme="bogus")
    monkeypatch.setattr(manager, "_get_config", lambda: config)

    manager.play_sound("move")

    assert manager._sound_index[(SOUND_THEME_CLASSIC, "move")] == 1


def test_rapid_retrigger_steals_the_oldest_instance(qapp, monkeypatch):
    """Cycling faster than a cue lasts never drops or stacks sounds.

    The pool wraps to the oldest instance and stops it so the newest play
    always wins (the lichess/Howler contract). This is the regression test
    for the original bug where Qt silently dropped reentrant plays and the
    move sound went inaudible from the fourth rapid step.
    """
    manager = _manager_with_fake_effects(monkeypatch)
    config = SimpleNamespace(
        sound_enabled=True, sound_volume=50, sound_theme=SOUND_THEME_CLASSIC
    )
    monkeypatch.setattr(manager, "_get_config", lambda: config)

    pool = manager._ensure_event_pool(SOUND_THEME_CLASSIC, "move")
    pool_size = len(pool)
    for _ in range(pool_size):
        manager.play_sound("move")

    # Every instance is now "busy", as if the cue outlasts the step rate.
    assert all(effect.plays == 1 for effect in pool)

    manager.play_sound("move")  # wraps the round-robin onto instance 0

    assert pool[0].stopped == 1
    assert pool[0].plays == 2
    # Nothing was dropped: pool_size + 1 total plays reached an instance.
    assert sum(effect.plays for effect in pool) == pool_size + 1


def _config(**overrides):
    """A stub config with every sound setting at its default."""
    base = dict(
        sound_enabled=True,
        sound_volume=50,
        sound_theme=SOUND_THEME_CLASSIC,
        sound_board_enabled=True,
        sound_game_enabled=True,
        sound_feedback_enabled=True,
        sound_coaching_enabled=True,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_play_sound_respects_category_toggles(qapp, monkeypatch):
    """Each category's switch gates only its own events."""
    manager = _manager_with_fake_effects(monkeypatch)
    played = []
    monkeypatch.setattr(
        manager, "_emit", lambda config, name, theme: played.append(name)
    )

    monkeypatch.setattr(
        manager, "_get_config", lambda: _config(sound_board_enabled=False)
    )
    manager.play_sound("move")
    manager.play_sound("game_end")

    monkeypatch.setattr(
        manager, "_get_config", lambda: _config(sound_game_enabled=False)
    )
    manager.play_sound("castle")

    assert played == ["game_end", "castle"]


def test_effective_volume_uses_the_single_master_volume(qapp, monkeypatch):
    """One volume governs every cue, clamped to [0, 1]."""
    manager = _manager_with_fake_effects(monkeypatch)

    assert manager._effective_volume(_config(sound_volume=50), "game_end") == pytest.approx(
        0.5
    )
    assert manager._effective_volume(_config(sound_volume=200), "move") == 1.0
    assert manager._effective_volume(_config(sound_volume=0), "blunder") == 0.0


def test_every_event_belongs_to_exactly_one_switch(qapp, monkeypatch):
    """No cue is governed by two categories: coaching has its own switch."""
    manager = _manager_with_fake_effects(monkeypatch)
    played = []
    monkeypatch.setattr(
        manager, "_emit", lambda config, name, theme: played.append(name)
    )

    # Turning feedback off must not silence coaching cues.
    monkeypatch.setattr(
        manager, "_get_config", lambda: _config(sound_feedback_enabled=False)
    )
    manager.play_sound("blunder")

    # The coaching switch silences only coaching cues.
    monkeypatch.setattr(
        manager, "_get_config", lambda: _config(sound_coaching_enabled=False)
    )
    manager.play_sound("mistake")
    manager.play_sound("analysis_complete")

    assert played == ["blunder", "analysis_complete"]


def test_preview_sound_ignores_enable_gates(qapp, monkeypatch):
    """Previews must be audible even when sounds are switched off."""
    manager = _manager_with_fake_effects(monkeypatch)
    config = _config(sound_enabled=False, sound_board_enabled=False)
    monkeypatch.setattr(manager, "_get_config", lambda: config)

    manager.preview_sound("move")

    assert manager.sounds[SOUND_THEME_CLASSIC]["move"][0].plays == 1


def test_preview_sound_uses_the_requested_theme(qapp, monkeypatch):
    manager = _manager_with_fake_effects(monkeypatch)
    config = _config(sound_theme=SOUND_THEME_STONE)
    monkeypatch.setattr(manager, "_get_config", lambda: config)

    manager.preview_sound("move")

    assert manager.sounds[SOUND_THEME_STONE]["move"][0].plays == 1
    assert SOUND_THEME_CLASSIC not in manager.sounds


def test_user_pack_pools_load_and_fall_back_per_event(qapp, monkeypatch, tmp_path):
    """A partial imported pack plays its own files and defaults for the rest."""
    import wave as wave_module

    monkeypatch.setattr(resources.ResourceManager, "_instance", None)
    monkeypatch.setattr("src.utils.sound_packs.get_user_data_dir", lambda: str(tmp_path))
    packs_dir = tmp_path / "sound_themes" / "MyPack"
    packs_dir.mkdir(parents=True)
    with wave_module.open(str(packs_dir / "move.wav"), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(44100)
        handle.writeframes(b"\x00\x00" * 100)

    monkeypatch.setattr(resources, "QSoundEffect", _FakeEffect)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", True)
    manager = resources.ResourceManager()

    # Lazy startup: pack is registered without building any QSoundEffect pools.
    assert manager.sounds == {}

    config = _config(sound_theme="MyPack")
    monkeypatch.setattr(manager, "_get_config", lambda: config)
    manager.play_sound("move")
    manager.play_sound("capture")  # missing in the pack

    assert set(manager.sounds["MyPack"]) == {"move"}
    assert manager.sounds["MyPack"]["move"][0].plays == 1
    assert manager.sounds[SOUND_THEME_CLASSIC]["capture"][0].plays == 1


def test_startup_creates_no_effects_and_switching_themes_releases_old_pool(
    qapp, monkeypatch
):
    """No QSoundEffect is created at boot or when sound is off; switching drops old theme."""
    manager = _manager_with_fake_effects(monkeypatch)
    assert manager.sounds == {}

    off_config = _config(sound_enabled=False, sound_theme=SOUND_THEME_CLASSIC)
    monkeypatch.setattr(manager, "_get_config", lambda: off_config)
    manager.play_sound("move")
    assert manager.sounds == {}

    classic_cfg = _config(sound_enabled=True, sound_theme=SOUND_THEME_CLASSIC)
    monkeypatch.setattr(manager, "_get_config", lambda: classic_cfg)
    manager.play_sound("move")
    assert set(manager.sounds) == {SOUND_THEME_CLASSIC}

    stone_cfg = _config(sound_enabled=True, sound_theme=SOUND_THEME_STONE)
    monkeypatch.setattr(manager, "_get_config", lambda: stone_cfg)
    manager.play_sound("move")
    assert set(manager.sounds) == {SOUND_THEME_STONE}
    assert SOUND_THEME_CLASSIC not in manager.sounds


def _manager_with_fake_effects(monkeypatch):
    """A ResourceManager whose effects are fakes and built lazily on demand."""
    monkeypatch.setattr(resources.ResourceManager, "_instance", None)
    monkeypatch.setattr(resources, "QSoundEffect", _FakeEffect)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", True)
    # Isolate from packs the developer may have imported into real user data.
    monkeypatch.setattr(resources, "scan_user_packs", lambda: [])

    manager = resources.ResourceManager()
    assert manager.sounds == {}
    return manager
