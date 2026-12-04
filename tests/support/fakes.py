# SPDX-License-Identifier: GPL-3.0-only
"""Shared fakes for boundary consumers.

Use these for code that only reads settings or calls a repository. Tests that
exercise real config or storage behaviour should use the real class with a
temporary path.
"""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any

from src.config.settings_schema import default_config


class FakeConfig:
    """Dict-backed ``ConfigManager`` stand-in with explicit missing-key errors.

    Supports the settings surface used by GUI consumers, including profiles and
    the derived ``player_usernames`` view. A ``broken`` fake raises on every
    read/write, which is how callers exercise defensive fallbacks.
    """

    def __init__(
        self,
        settings: dict[str, Any] | None = None,
        *,
        profiles: list[dict[str, Any]] | None = None,
        active_profile: str = "",
        broken: bool = False,
        **overrides: Any,
    ) -> None:
        self.config = deepcopy(default_config())
        if settings:
            self.config.update(deepcopy(settings))
        self.config.update(deepcopy(overrides))
        self.profiles = deepcopy(
            profiles if profiles is not None else self.config.get("llm_profiles", [])
        )
        self.active_profile = active_profile or self.config.get("llm_active_profile", "")
        self.config["llm_profiles"] = deepcopy(self.profiles)
        self.config["llm_active_profile"] = self.active_profile
        self.broken = broken
        self.saved = 0

    def _check(self) -> None:
        if self.broken:
            raise RuntimeError("config unavailable")

    def get(self, key: str, default: Any = None) -> Any:
        self._check()
        if key == "llm_profiles":
            return self.get_profiles()
        return self.config.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._check()
        if key == "llm_profiles":
            self.set_profiles(value)
            return
        self.config[key] = value
        if key == "llm_active_profile":
            self.active_profile = value

    def save_config(self) -> None:
        self._check()
        self.saved += 1

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value)

    def get_profiles(self) -> list[dict[str, Any]]:
        self._check()
        return deepcopy(self.profiles)

    def set_profiles(self, profiles: list[dict[str, Any]], active_name: str = "") -> None:
        self._check()
        self.profiles = deepcopy(profiles)
        self.config["llm_profiles"] = deepcopy(self.profiles)
        if active_name:
            self.active_profile = active_name
            self.config["llm_active_profile"] = active_name

    @property
    def llm_active_profile(self) -> str:
        return self.config.get("llm_active_profile", "")

    @llm_active_profile.setter
    def llm_active_profile(self, value: str) -> None:
        self.config["llm_active_profile"] = value
        self.active_profile = value

    @property
    def player_usernames(self) -> tuple[str, ...]:
        names = (
            self.config.get("chesscom_username", ""),
            self.config.get("lichess_username", ""),
        )
        return tuple(name.strip().casefold() for name in names if name.strip())

    def __getattr__(self, name: str) -> Any:
        self._check()
        config = self.__dict__.get("config", {})
        if name in config:
            return config[name]
        raise AttributeError(name)


def make_config(
    settings: dict[str, Any] | None = None,
    *,
    profiles: list[dict[str, Any]] | None = None,
    active_profile: str = "",
    broken: bool = False,
    **overrides: Any,
) -> FakeConfig:
    """Build one settings fake for GUI and worker consumers."""
    return FakeConfig(
        settings,
        profiles=profiles,
        active_profile=active_profile,
        broken=broken,
        **overrides,
    )


def make_openai_client(
    *,
    reply: str = "ok",
    init_capture: dict[str, Any] | None = None,
    request_capture: dict[str, Any] | None = None,
    error: Exception | None = None,
):
    """Return an ``OpenAI`` replacement for service tests.

    The fake records constructor and request kwargs and returns one
    completion with ``reply`` as the assistant content.
    """

    class FakeOpenAI:
        def __init__(self, **kwargs: Any) -> None:
            if init_capture is not None:
                init_capture.update(kwargs)
            self.chat = SimpleNamespace(
                completions=SimpleNamespace(create=self._create)
            )

        def _create(self, **kwargs: Any):
            if request_capture is not None:
                request_capture.update(kwargs)
            if error is not None:
                raise error
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content=reply)
                    )
                ]
            )

    return FakeOpenAI



