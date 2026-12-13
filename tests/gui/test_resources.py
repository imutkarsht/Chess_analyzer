# SPDX-License-Identifier: GPL-3.0-only
"""Resource manager degradation when QtMultimedia is unavailable."""

from __future__ import annotations

from types import SimpleNamespace

import src.gui.resources as resources
from src.utils.sound_events import (
    BLUNDER_SOUND,
    GAME_END_SOUND,
    MOVE_SOUND,
    SOUND_THEME_CLASSIC,
    SOUND_THEME_STONE,
    SOUND_THEMES,
)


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
    assert manager._sound_index[(SOUND_THEME_CLASSIC, "move")] == 0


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

    pool = manager.sounds[SOUND_THEME_CLASSIC]["move"]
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


def _manager_with_fake_effects(monkeypatch):
    """A ResourceManager whose effects are fakes, with every pool preloaded."""
    monkeypatch.setattr(resources.ResourceManager, "_instance", None)

    class _FakeEffect:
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

    monkeypatch.setattr(resources, "QSoundEffect", _FakeEffect)
    monkeypatch.setattr(resources, "_SOUND_AVAILABLE", True)

    manager = resources.ResourceManager()
    # Every bundled theme is complete, so the full preload succeeds.
    assert set(manager.sounds) == set(SOUND_THEMES)
    for theme, pools in manager.sounds.items():
        assert set(pools) == set(resources.SOUND_EVENTS), f"{theme} has holes"
    return manager
