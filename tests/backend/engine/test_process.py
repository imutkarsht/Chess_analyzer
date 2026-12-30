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


def test_force_stop_engine_process_kills_transport_and_process():
    events: list[str] = []

    class _Transport:
        def kill(self):
            events.append("transport.kill")

        def close(self):
            events.append("transport.close")

    class _Process:
        def kill(self):
            events.append("process.kill")

    class _Engine:
        transport = _Transport()
        process = _Process()

    process.force_stop_engine_process(None)
    process.force_stop_engine_process(_Engine())

    assert events == ["transport.kill", "transport.close", "process.kill"]

