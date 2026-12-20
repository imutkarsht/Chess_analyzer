# SPDX-License-Identifier: GPL-3.0-only
"""Shared engine subprocess options."""

from __future__ import annotations

import src.backend.engine.process as process


def test_engine_subprocesses_hide_console_windows_on_windows(monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "win32")

    assert process.hidden_console_kwargs() == {
        "creationflags": process._CREATE_NO_WINDOW
    }


def test_engine_subprocesses_use_plain_kwargs_off_windows(monkeypatch):
    monkeypatch.setattr(process.sys, "platform", "linux")

    assert process.hidden_console_kwargs() == {}
