# SPDX-License-Identifier: GPL-3.0-only
"""Resource manager degradation when QtMultimedia is unavailable."""

from __future__ import annotations

from types import SimpleNamespace

import src.gui.resources as resources


def test_sound_is_disabled_when_qtmultimedia_is_unavailable(qapp, monkeypatch):
    """Headless/minimal Linux installs must still construct the manager."""
    monkeypatch.setattr(resources, "QSoundEffect", None)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", False)
    monkeypatch.setattr(resources.ResourceManager, "_instance", None)

    manager = resources.ResourceManager()

    assert manager.sounds == {}
    manager.play_sound("move")


def test_coaching_sound_is_gated_by_its_setting(qapp, monkeypatch):
    """Coaching cues only play when the user opts in."""
    monkeypatch.setattr(resources.ResourceManager, "_instance", None)

    class _FakeEffect:
        def __init__(self):
            self.volume = 0.5

        def setSource(self, _url):
            pass

        def setVolume(self, volume):
            self.volume = volume

        def isPlaying(self):
            return False

        def stop(self):
            pass

        def play(self):
            pass

    monkeypatch.setattr(resources, "QSoundEffect", _FakeEffect)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", True)

    manager = resources.ResourceManager()
    # Every registry WAV exists on disk, so the full preload succeeds.
    assert len(manager.sounds) == len(resources.SOUND_EVENTS)

    played = []
    monkeypatch.setattr(manager, "play_sound", lambda name: played.append(name))

    disabled = SimpleNamespace(sound_coaching_enabled=False)
    enabled = SimpleNamespace(sound_coaching_enabled=True)
    monkeypatch.setattr(manager, "_get_config", lambda: disabled)
    manager.play_coaching_sound("blunder")

    monkeypatch.setattr(manager, "_get_config", lambda: enabled)
    manager.play_coaching_sound("blunder")

    assert played == ["blunder"]
